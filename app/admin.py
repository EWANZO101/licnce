"""
License Manager - Admin Routes
"""
from flask import Blueprint, render_template, redirect, url_for, flash, request, jsonify
from flask_login import login_required, current_user
from datetime import datetime, timedelta
from app import db
from app.models import (
    License, Customer, Product, ProductTier, 
    LicenseActivation, ActivityLog
)

bp = Blueprint('admin', __name__)


def log_activity(action, entity_type=None, entity_id=None, details=None):
    """Log admin activity"""
    log = ActivityLog(
        admin_id=current_user.id,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        details=details,
        ip_address=request.remote_addr
    )
    db.session.add(log)
    db.session.commit()


# ==================== DASHBOARD ====================

@bp.route('/')
@login_required
def dashboard():
    """Admin dashboard"""
    # Stats
    total_licenses = License.query.count()
    active_licenses = License.query.filter_by(status='active').count()
    total_customers = Customer.query.count()
    
    # Recent activity
    recent_licenses = License.query.order_by(License.created_at.desc()).limit(5).all()
    recent_activations = LicenseActivation.query.order_by(
        LicenseActivation.activated_at.desc()
    ).limit(10).all()
    
    # Expiring soon (30 days)
    expiring_soon = License.query.filter(
        License.status == 'active',
        License.expires_at != None,
        License.expires_at <= datetime.utcnow() + timedelta(days=30),
        License.expires_at > datetime.utcnow()
    ).count()
    
    # Revenue (simple calculation)
    # In production, you'd track actual payments
    
    return render_template('admin/dashboard.html',
        total_licenses=total_licenses,
        active_licenses=active_licenses,
        total_customers=total_customers,
        expiring_soon=expiring_soon,
        recent_licenses=recent_licenses,
        recent_activations=recent_activations
    )


# ==================== LICENSES ====================

@bp.route('/licenses')
@login_required
def licenses():
    """List all licenses"""
    page = request.args.get('page', 1, type=int)
    status = request.args.get('status', 'all')
    search = request.args.get('search', '')
    
    query = License.query
    
    if status != 'all':
        query = query.filter_by(status=status)
    
    if search:
        query = query.filter(
            (License.license_key.ilike(f'%{search}%')) |
            (License.domain.ilike(f'%{search}%'))
        )
    
    licenses = query.order_by(License.created_at.desc()).paginate(page=page, per_page=20)
    
    # Counts
    counts = {
        'all': License.query.count(),
        'active': License.query.filter_by(status='active').count(),
        'suspended': License.query.filter_by(status='suspended').count(),
        'revoked': License.query.filter_by(status='revoked').count(),
        'expired': License.query.filter(
            License.expires_at < datetime.utcnow()
        ).count()
    }
    
    return render_template('admin/licenses.html',
        licenses=licenses,
        counts=counts,
        current_status=status,
        search=search
    )


@bp.route('/licenses/create', methods=['GET', 'POST'])
@login_required
def create_license():
    """Create a new license"""
    products = Product.query.filter_by(is_active=True).all()
    tiers = ProductTier.query.filter_by(is_active=True).all()
    customers = Customer.query.filter_by(is_active=True).order_by(Customer.company_name).all()
    
    if request.method == 'POST':
        # Generate unique key
        while True:
            license_key = License.generate_key()
            if not License.query.filter_by(license_key=license_key).first():
                break
        
        # Calculate expiration
        duration = request.form.get('duration')
        expires_at = None
        if duration == 'monthly':
            expires_at = datetime.utcnow() + timedelta(days=30)
        elif duration == 'yearly':
            expires_at = datetime.utcnow() + timedelta(days=365)
        elif duration == 'custom':
            custom_date = request.form.get('custom_expiry')
            if custom_date:
                expires_at = datetime.strptime(custom_date, '%Y-%m-%d')
        
        license = License(
            license_key=license_key,
            product_id=request.form.get('product_id'),
            tier_id=request.form.get('tier_id'),
            customer_id=request.form.get('customer_id') or None,
            max_activations=request.form.get('max_activations', 1, type=int),
            expires_at=expires_at,
            domain=request.form.get('domain') or None,
            notes=request.form.get('notes'),
            created_by=current_user.id
        )
        
        db.session.add(license)
        db.session.commit()
        
        log_activity('create_license', 'license', license.id, f'Created license {license_key}')
        
        flash(f'License created: {license_key}', 'success')
        return redirect(url_for('admin.view_license', id=license.id))
    
    return render_template('admin/create_license.html',
        products=products,
        tiers=tiers,
        customers=customers
    )


@bp.route('/licenses/<int:id>')
@login_required
def view_license(id):
    """View license details"""
    license = License.query.get_or_404(id)
    activations = license.activations.order_by(LicenseActivation.activated_at.desc()).all()
    
    return render_template('admin/view_license.html',
        license=license,
        activations=activations
    )


@bp.route('/licenses/<int:id>/edit', methods=['GET', 'POST'])
@login_required
def edit_license(id):
    """Edit license"""
    license = License.query.get_or_404(id)
    tiers = ProductTier.query.filter_by(product_id=license.product_id, is_active=True).all()
    customers = Customer.query.filter_by(is_active=True).order_by(Customer.company_name).all()
    
    if request.method == 'POST':
        license.tier_id = request.form.get('tier_id')
        license.customer_id = request.form.get('customer_id') or None
        license.max_activations = request.form.get('max_activations', 1, type=int)
        license.domain = request.form.get('domain') or None
        license.notes = request.form.get('notes')
        
        # Update expiry
        expiry_date = request.form.get('expires_at')
        if expiry_date:
            license.expires_at = datetime.strptime(expiry_date, '%Y-%m-%d')
        else:
            license.expires_at = None
        
        db.session.commit()
        
        log_activity('edit_license', 'license', license.id, f'Updated license {license.license_key}')
        
        flash('License updated', 'success')
        return redirect(url_for('admin.view_license', id=license.id))
    
    return render_template('admin/edit_license.html',
        license=license,
        tiers=tiers,
        customers=customers
    )


@bp.route('/licenses/<int:id>/status', methods=['POST'])
@login_required
def change_license_status(id):
    """Change license status"""
    license = License.query.get_or_404(id)
    new_status = request.form.get('status')
    
    if new_status in ['active', 'suspended', 'revoked']:
        old_status = license.status
        license.status = new_status
        db.session.commit()
        
        log_activity('change_status', 'license', license.id, 
            f'Changed status from {old_status} to {new_status}')
        
        flash(f'License status changed to {new_status}', 'success')
    
    return redirect(url_for('admin.view_license', id=license.id))


@bp.route('/licenses/<int:id>/extend', methods=['POST'])
@login_required
def extend_license(id):
    """Extend license expiration"""
    license = License.query.get_or_404(id)
    days = request.form.get('days', 30, type=int)
    
    if license.expires_at:
        base_date = max(license.expires_at, datetime.utcnow())
    else:
        base_date = datetime.utcnow()
    
    license.expires_at = base_date + timedelta(days=days)
    db.session.commit()
    
    log_activity('extend_license', 'license', license.id, f'Extended by {days} days')
    
    flash(f'License extended by {days} days', 'success')
    return redirect(url_for('admin.view_license', id=license.id))


@bp.route('/licenses/<int:id>/reset-activations', methods=['POST'])
@login_required
def reset_activations(id):
    """Reset license activations"""
    license = License.query.get_or_404(id)
    
    # Deactivate all activations
    LicenseActivation.query.filter_by(license_id=license.id, is_active=True).update({
        'is_active': False,
        'deactivated_at': datetime.utcnow()
    })
    license.current_activations = 0
    db.session.commit()
    
    log_activity('reset_activations', 'license', license.id, 'Reset all activations')
    
    flash('Activations reset', 'success')
    return redirect(url_for('admin.view_license', id=license.id))


# ==================== CUSTOMERS ====================

@bp.route('/customers')
@login_required
def customers():
    """List all customers"""
    page = request.args.get('page', 1, type=int)
    search = request.args.get('search', '')
    
    query = Customer.query
    
    if search:
        query = query.filter(
            (Customer.email.ilike(f'%{search}%')) |
            (Customer.company_name.ilike(f'%{search}%')) |
            (Customer.contact_name.ilike(f'%{search}%'))
        )
    
    customers = query.order_by(Customer.created_at.desc()).paginate(page=page, per_page=20)
    
    return render_template('admin/customers.html', customers=customers, search=search)


@bp.route('/customers/create', methods=['GET', 'POST'])
@login_required
def create_customer():
    """Create a new customer"""
    if request.method == 'POST':
        email = request.form.get('email', '').lower()
        
        if Customer.query.filter_by(email=email).first():
            flash('Email already exists', 'error')
            return redirect(url_for('admin.create_customer'))
        
        customer = Customer(
            email=email,
            company_name=request.form.get('company_name'),
            contact_name=request.form.get('contact_name'),
            phone=request.form.get('phone'),
            address=request.form.get('address'),
            notes=request.form.get('notes')
        )
        
        db.session.add(customer)
        db.session.commit()
        
        log_activity('create_customer', 'customer', customer.id, f'Created customer {email}')
        
        flash('Customer created', 'success')
        return redirect(url_for('admin.view_customer', id=customer.id))
    
    return render_template('admin/create_customer.html')


@bp.route('/customers/<int:id>')
@login_required
def view_customer(id):
    """View customer details"""
    customer = Customer.query.get_or_404(id)
    licenses = customer.licenses.order_by(License.created_at.desc()).all()
    
    return render_template('admin/view_customer.html',
        customer=customer,
        licenses=licenses
    )


@bp.route('/customers/<int:id>/edit', methods=['GET', 'POST'])
@login_required
def edit_customer(id):
    """Edit customer"""
    customer = Customer.query.get_or_404(id)
    
    if request.method == 'POST':
        customer.company_name = request.form.get('company_name')
        customer.contact_name = request.form.get('contact_name')
        customer.phone = request.form.get('phone')
        customer.address = request.form.get('address')
        customer.notes = request.form.get('notes')
        customer.is_active = 'is_active' in request.form
        
        db.session.commit()
        
        flash('Customer updated', 'success')
        return redirect(url_for('admin.view_customer', id=customer.id))
    
    return render_template('admin/edit_customer.html', customer=customer)


# ==================== PRODUCTS & TIERS ====================

@bp.route('/products')
@login_required
def products():
    """List products and tiers"""
    products = Product.query.all()
    return render_template('admin/products.html', products=products)


@bp.route('/products/<int:id>/tiers', methods=['GET', 'POST'])
@login_required
def edit_tiers(id):
    """Edit product tiers"""
    product = Product.query.get_or_404(id)
    
    if request.method == 'POST':
        tier_id = request.form.get('tier_id')
        tier = ProductTier.query.get(tier_id)
        
        if tier and tier.product_id == product.id:
            tier.name = request.form.get('name')
            tier.price_monthly = request.form.get('price_monthly', 0, type=float)
            tier.price_yearly = request.form.get('price_yearly', 0, type=float)
            tier.max_users = request.form.get('max_users', 0, type=int)
            
            # Features
            features = {}
            for key in ['schedule', 'leave', 'tasks', 'board', 'finance', 'reports', 'api_access', 'white_label']:
                features[key] = key in request.form
            tier.features = features
            
            db.session.commit()
            flash('Tier updated', 'success')
        
        return redirect(url_for('admin.edit_tiers', id=product.id))
    
    return render_template('admin/edit_tiers.html', product=product)


# ==================== ACTIVITY LOG ====================

@bp.route('/activity')
@login_required
def activity_log():
    """View activity log"""
    page = request.args.get('page', 1, type=int)
    logs = ActivityLog.query.order_by(ActivityLog.created_at.desc()).paginate(page=page, per_page=50)
    
    return render_template('admin/activity_log.html', logs=logs)


# ==================== BULK OPERATIONS ====================

@bp.route('/licenses/bulk-create', methods=['GET', 'POST'])
@login_required
def bulk_create_licenses():
    """Create multiple licenses at once"""
    products = Product.query.filter_by(is_active=True).all()
    tiers = ProductTier.query.filter_by(is_active=True).all()
    
    if request.method == 'POST':
        count = request.form.get('count', 1, type=int)
        count = min(count, 100)  # Max 100 at once
        
        product_id = request.form.get('product_id')
        tier_id = request.form.get('tier_id')
        
        duration = request.form.get('duration')
        expires_at = None
        if duration == 'monthly':
            expires_at = datetime.utcnow() + timedelta(days=30)
        elif duration == 'yearly':
            expires_at = datetime.utcnow() + timedelta(days=365)
        
        created_keys = []
        for _ in range(count):
            while True:
                license_key = License.generate_key()
                if not License.query.filter_by(license_key=license_key).first():
                    break
            
            license = License(
                license_key=license_key,
                product_id=product_id,
                tier_id=tier_id,
                max_activations=1,
                expires_at=expires_at,
                created_by=current_user.id
            )
            db.session.add(license)
            created_keys.append(license_key)
        
        db.session.commit()
        
        log_activity('bulk_create', 'license', None, f'Created {count} licenses')
        
        flash(f'{count} licenses created', 'success')
        return render_template('admin/bulk_result.html', keys=created_keys)
    
    return render_template('admin/bulk_create.html', products=products, tiers=tiers)


# ==================== API for AJAX ====================

@bp.route('/api/tiers/<int:product_id>')
@login_required
def get_tiers(product_id):
    """Get tiers for a product (AJAX)"""
    tiers = ProductTier.query.filter_by(product_id=product_id, is_active=True).all()
    return jsonify([{
        'id': t.id,
        'name': t.name,
        'code': t.code,
        'max_users': t.max_users
    } for t in tiers])

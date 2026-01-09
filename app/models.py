"""
License Manager - Database Models
"""
from datetime import datetime, timedelta
from werkzeug.security import generate_password_hash, check_password_hash
from flask_login import UserMixin
from app import db
import secrets
import hashlib
import string


class AdminUser(UserMixin, db.Model):
    """Admin users for license management"""
    __tablename__ = 'admin_users'
    
    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(120), unique=True, nullable=False)
    password_hash = db.Column(db.String(256), nullable=False)
    name = db.Column(db.String(100), nullable=False)
    is_active = db.Column(db.Boolean, default=True)
    is_superadmin = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    last_login = db.Column(db.DateTime)
    
    def set_password(self, password):
        self.password_hash = generate_password_hash(password)
    
    def check_password(self, password):
        return check_password_hash(self.password_hash, password)


class Product(db.Model):
    """Products that can be licensed"""
    __tablename__ = 'products'
    
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    code = db.Column(db.String(50), unique=True, nullable=False)  # e.g., 'MYSTIC_SHORES'
    description = db.Column(db.Text)
    is_active = db.Column(db.Boolean, default=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    
    tiers = db.relationship('ProductTier', backref='product', lazy='dynamic')
    licenses = db.relationship('License', backref='product', lazy='dynamic')


class ProductTier(db.Model):
    """Product tiers/plans"""
    __tablename__ = 'product_tiers'
    
    id = db.Column(db.Integer, primary_key=True)
    product_id = db.Column(db.Integer, db.ForeignKey('products.id'), nullable=False)
    name = db.Column(db.String(50), nullable=False)  # e.g., 'Basic', 'Pro', 'Enterprise'
    code = db.Column(db.String(50), nullable=False)  # e.g., 'basic', 'pro', 'enterprise'
    price_monthly = db.Column(db.Numeric(10, 2), default=0)
    price_yearly = db.Column(db.Numeric(10, 2), default=0)
    max_users = db.Column(db.Integer, default=0)  # 0 = unlimited
    features = db.Column(db.JSON)  # {"finance": true, "tasks": true, ...}
    is_active = db.Column(db.Boolean, default=True)
    sort_order = db.Column(db.Integer, default=0)
    
    licenses = db.relationship('License', backref='tier', lazy='dynamic')


class Customer(db.Model):
    """Customers who purchase licenses"""
    __tablename__ = 'customers'
    
    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(120), unique=True, nullable=False)
    company_name = db.Column(db.String(200))
    contact_name = db.Column(db.String(100))
    phone = db.Column(db.String(50))
    address = db.Column(db.Text)
    notes = db.Column(db.Text)
    is_active = db.Column(db.Boolean, default=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    
    licenses = db.relationship('License', backref='customer', lazy='dynamic')


class License(db.Model):
    """License keys"""
    __tablename__ = 'licenses'
    
    id = db.Column(db.Integer, primary_key=True)
    license_key = db.Column(db.String(50), unique=True, nullable=False, index=True)
    product_id = db.Column(db.Integer, db.ForeignKey('products.id'), nullable=False)
    tier_id = db.Column(db.Integer, db.ForeignKey('product_tiers.id'), nullable=False)
    customer_id = db.Column(db.Integer, db.ForeignKey('customers.id'))
    
    # License details
    status = db.Column(db.String(20), default='active')  # active, suspended, revoked, expired
    max_activations = db.Column(db.Integer, default=1)
    current_activations = db.Column(db.Integer, default=0)
    
    # Dates
    issued_at = db.Column(db.DateTime, default=datetime.utcnow)
    expires_at = db.Column(db.DateTime)  # NULL = lifetime
    activated_at = db.Column(db.DateTime)
    
    # Metadata
    domain = db.Column(db.String(200))  # Lock to domain
    hardware_id = db.Column(db.String(200))  # Lock to hardware
    notes = db.Column(db.Text)
    
    created_by = db.Column(db.Integer, db.ForeignKey('admin_users.id'))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    
    activations = db.relationship('LicenseActivation', backref='license', lazy='dynamic')
    creator = db.relationship('AdminUser', backref='licenses_created')
    
    @staticmethod
    def generate_key():
        """Generate a unique license key in format: XXXX-XXXX-XXXX-XXXX"""
        chars = string.ascii_uppercase + string.digits
        segments = []
        for _ in range(4):
            segment = ''.join(secrets.choice(chars) for _ in range(4))
            segments.append(segment)
        return '-'.join(segments)
    
    @property
    def is_valid(self):
        """Check if license is valid"""
        if self.status != 'active':
            return False
        if self.expires_at and self.expires_at < datetime.utcnow():
            return False
        return True
    
    @property
    def is_expired(self):
        """Check if license is expired"""
        if self.expires_at and self.expires_at < datetime.utcnow():
            return True
        return False
    
    @property
    def days_until_expiry(self):
        """Days until expiration"""
        if not self.expires_at:
            return None
        delta = self.expires_at - datetime.utcnow()
        return max(0, delta.days)
    
    def to_dict(self):
        """Convert to dictionary for API response"""
        return {
            'license_key': self.license_key,
            'product': self.product.code,
            'tier': self.tier.code,
            'tier_name': self.tier.name,
            'status': self.status,
            'is_valid': self.is_valid,
            'max_users': self.tier.max_users,
            'features': self.tier.features or {},
            'expires_at': self.expires_at.isoformat() if self.expires_at else None,
            'days_until_expiry': self.days_until_expiry,
        }


class LicenseActivation(db.Model):
    """Track license activations"""
    __tablename__ = 'license_activations'
    
    id = db.Column(db.Integer, primary_key=True)
    license_id = db.Column(db.Integer, db.ForeignKey('licenses.id'), nullable=False)
    
    # Activation info
    domain = db.Column(db.String(200))
    ip_address = db.Column(db.String(50))
    hardware_id = db.Column(db.String(200))
    server_info = db.Column(db.JSON)
    
    # Status
    is_active = db.Column(db.Boolean, default=True)
    activated_at = db.Column(db.DateTime, default=datetime.utcnow)
    last_check = db.Column(db.DateTime, default=datetime.utcnow)
    deactivated_at = db.Column(db.DateTime)


class ActivityLog(db.Model):
    """Activity logging"""
    __tablename__ = 'activity_logs'
    
    id = db.Column(db.Integer, primary_key=True)
    admin_id = db.Column(db.Integer, db.ForeignKey('admin_users.id'))
    action = db.Column(db.String(50), nullable=False)
    entity_type = db.Column(db.String(50))
    entity_id = db.Column(db.Integer)
    details = db.Column(db.Text)
    ip_address = db.Column(db.String(50))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    
    admin = db.relationship('AdminUser', backref='activity_logs')

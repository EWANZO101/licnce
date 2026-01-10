"""
License Manager - API Routes for License Validation
"""
from flask import Blueprint, request, jsonify
from datetime import datetime
from app import db
from app.models import License, LicenseActivation, LicenseIPHistory

bp = Blueprint('api', __name__)


@bp.route('/validate', methods=['POST'])
def validate_license():
    """Validate a license key and auto-register IP"""
    data = request.get_json() or {}
    license_key = data.get('license_key', '').upper().strip()
    domain = data.get('domain', '')
    hardware_id = data.get('hardware_id', '')
    client_ip = request.headers.get('X-Forwarded-For', request.remote_addr).split(',')[0].strip()
    
    if not license_key:
        return jsonify({'valid': False, 'error': 'No license key provided'}), 200
    
    license = License.query.filter_by(license_key=license_key).first()
    
    if not license:
        return jsonify({'valid': False, 'error': 'Invalid license key'}), 200
    
    if license.status == 'revoked':
        return jsonify({'valid': False, 'error': 'License has been revoked'}), 200
    
    if license.status == 'suspended':
        return jsonify({'valid': False, 'error': 'License has been suspended'}), 200
    
    if license.status != 'active':
        return jsonify({'valid': False, 'error': f'License status: {license.status}'}), 200
    
    if license.is_expired:
        return jsonify({'valid': False, 'error': 'License has expired'}), 200
    
    # Check domain lock
    if license.domain and domain:
        if not domain.lower().endswith(license.domain.lower()):
            return jsonify({'valid': False, 'error': 'License not valid for this domain'}), 200
    
    # Handle IP lock
    if license.product.require_ip_lock:
        if not license.allowed_ips:
            # First use - auto-register this IP
            license.allowed_ips = [client_ip]
            license.last_ip_change = datetime.utcnow()
            
            # Log IP history
            history = LicenseIPHistory(
                license_id=license.id,
                ip_address=client_ip,
                action='auto_registered',
                changed_by='api'
            )
            db.session.add(history)
            db.session.commit()
        elif client_ip not in license.allowed_ips:
            return jsonify({
                'valid': False,
                'error': f'License not authorized for IP: {client_ip}',
                'error_code': 'IP_MISMATCH',
                'your_ip': client_ip,
                'allowed_ips': license.allowed_ips
            }), 200
    
    # Update or create activation record
    activation = LicenseActivation.query.filter_by(
        license_id=license.id,
        is_active=True
    ).first()
    
    if activation:
        activation.last_check = datetime.utcnow()
        activation.ip_address = client_ip
    else:
        # Create activation if under limit
        active_count = LicenseActivation.query.filter_by(license_id=license.id, is_active=True).count()
        if active_count < license.max_activations:
            activation = LicenseActivation(
                license_id=license.id,
                domain=domain,
                ip_address=client_ip,
                hardware_id=hardware_id
            )
            db.session.add(activation)
            license.current_activations = active_count + 1
            if not license.activated_at:
                license.activated_at = datetime.utcnow()
    
    db.session.commit()
    
    # Build features list
    features = []
    if license.tier and license.tier.features:
        for feature, enabled in license.tier.features.items():
            if enabled:
                features.append(feature)
    
    return jsonify({
        'valid': True,
        'product': license.product.code,
        'tier': license.tier.code,
        'tier_name': license.tier.name,
        'max_users': license.tier.max_users,
        'features': features,
        'expires_at': license.expires_at.isoformat() if license.expires_at else None,
        'days_until_expiry': license.days_until_expiry,
        'customer': license.customer.company_name if license.customer else None,
        'your_ip': client_ip,
        'allowed_ips': license.allowed_ips
    }), 200


@bp.route('/activate', methods=['POST'])
def activate_license():
    """Activate a license on a server"""
    data = request.get_json() or {}
    license_key = data.get('license_key', '').upper().strip()
    domain = data.get('domain', '')
    hardware_id = data.get('hardware_id', '')
    hostname = data.get('hostname', '')
    client_ip = request.headers.get('X-Forwarded-For', request.remote_addr).split(',')[0].strip()
    
    if not license_key:
        return jsonify({'success': False, 'error': 'No license key provided'}), 200
    
    license = License.query.filter_by(license_key=license_key).first()
    
    if not license:
        return jsonify({'success': False, 'error': 'Invalid license key'}), 200
    
    if not license.is_valid:
        return jsonify({'success': False, 'error': f'License is {license.status}'}), 200
    
    # Handle IP lock - auto-register on first activation
    if license.product.require_ip_lock:
        if not license.allowed_ips:
            # First activation - register this IP
            license.allowed_ips = [client_ip]
            license.last_ip_change = datetime.utcnow()
            
            history = LicenseIPHistory(
                license_id=license.id,
                ip_address=client_ip,
                action='auto_registered',
                changed_by='api'
            )
            db.session.add(history)
        elif client_ip not in license.allowed_ips:
            # Check if we can add more IPs
            if len(license.allowed_ips) < license.product.max_ip_addresses:
                license.allowed_ips = license.allowed_ips + [client_ip]
                license.last_ip_change = datetime.utcnow()
                
                history = LicenseIPHistory(
                    license_id=license.id,
                    ip_address=client_ip,
                    action='auto_added',
                    changed_by='api'
                )
                db.session.add(history)
            else:
                return jsonify({
                    'success': False,
                    'error': f'License not authorized for IP: {client_ip}. Max IPs ({license.product.max_ip_addresses}) reached.',
                    'error_code': 'IP_MISMATCH',
                    'your_ip': client_ip,
                    'allowed_ips': license.allowed_ips
                }), 200
    
    # Check existing activation for this hardware/domain
    existing = None
    if hardware_id:
        existing = LicenseActivation.query.filter_by(
            license_id=license.id,
            hardware_id=hardware_id,
            is_active=True
        ).first()
    
    if existing:
        existing.last_check = datetime.utcnow()
        existing.ip_address = client_ip
        existing.domain = domain
        existing.hostname = hostname if hasattr(existing, 'hostname') else None
        db.session.commit()
        
        return jsonify({
            'success': True,
            'message': 'Activation updated',
            'license': license.to_dict(),
            'your_ip': client_ip,
            'allowed_ips': license.allowed_ips
        }), 200
    
    # Check max activations
    active_count = LicenseActivation.query.filter_by(license_id=license.id, is_active=True).count()
    if license.max_activations > 0 and active_count >= license.max_activations:
        return jsonify({
            'success': False,
            'error': f'Maximum activations reached ({license.max_activations})',
            'error_code': 'MAX_ACTIVATIONS'
        }), 200
    
    # Create new activation
    activation = LicenseActivation(
        license_id=license.id,
        domain=domain,
        ip_address=client_ip,
        hardware_id=hardware_id,
        server_info={'hostname': hostname}
    )
    db.session.add(activation)
    
    license.current_activations = active_count + 1
    if not license.activated_at:
        license.activated_at = datetime.utcnow()
    
    db.session.commit()
    
    return jsonify({
        'success': True,
        'message': 'License activated',
        'license': license.to_dict(),
        'activation_id': activation.id,
        'your_ip': client_ip,
        'allowed_ips': license.allowed_ips
    }), 200


@bp.route('/deactivate', methods=['POST'])
def deactivate_license():
    """Deactivate a license"""
    data = request.get_json() or {}
    license_key = data.get('license_key', '').upper().strip()
    activation_id = data.get('activation_id')
    
    if not license_key:
        return jsonify({'success': False, 'error': 'No license key provided'}), 200
    
    license = License.query.filter_by(license_key=license_key).first()
    
    if not license:
        return jsonify({'success': False, 'error': 'Invalid license key'}), 200
    
    if activation_id:
        activation = LicenseActivation.query.filter_by(
            id=activation_id,
            license_id=license.id,
            is_active=True
        ).first()
    else:
        activation = LicenseActivation.query.filter_by(
            license_id=license.id,
            is_active=True
        ).order_by(LicenseActivation.activated_at.desc()).first()
    
    if activation:
        activation.is_active = False
        activation.deactivated_at = datetime.utcnow()
        license.current_activations = max(0, license.current_activations - 1)
        db.session.commit()
        
        return jsonify({'success': True, 'message': 'License deactivated'}), 200
    
    return jsonify({'success': False, 'error': 'No active activation found'}), 200


@bp.route('/heartbeat', methods=['POST'])
def heartbeat():
    """Periodic heartbeat check"""
    data = request.get_json() or {}
    license_key = data.get('license_key', '').upper().strip()
    activation_id = data.get('activation_id')
    client_ip = request.headers.get('X-Forwarded-For', request.remote_addr).split(',')[0].strip()
    
    if not license_key:
        return jsonify({'valid': False, 'error': 'No license key'}), 200
    
    license = License.query.filter_by(license_key=license_key).first()
    
    if not license or not license.is_valid:
        return jsonify({'valid': False, 'error': 'License invalid or expired'}), 200
    
    # Check IP
    if license.product.require_ip_lock and license.allowed_ips:
        if client_ip not in license.allowed_ips:
            return jsonify({
                'valid': False,
                'error': f'IP {client_ip} not authorized',
                'your_ip': client_ip
            }), 200
    
    # Update activation
    if activation_id:
        activation = LicenseActivation.query.filter_by(
            id=activation_id,
            license_id=license.id,
            is_active=True
        ).first()
        
        if activation:
            activation.last_check = datetime.utcnow()
            activation.ip_address = client_ip
            db.session.commit()
    
    return jsonify({
        'valid': True,
        'license': license.to_dict(),
        'your_ip': client_ip
    }), 200


@bp.route('/info/<license_key>')
def license_info(license_key):
    """Get public license info"""
    license = License.query.filter_by(license_key=license_key.upper()).first()
    
    if not license:
        return jsonify({'error': 'License not found'}), 404
    
    return jsonify({
        'valid': license.is_valid,
        'status': license.status,
        'tier': license.tier.name if license.tier else None,
        'expires_at': license.expires_at.isoformat() if license.expires_at else None
    }), 200


@bp.route('/my-ip', methods=['GET'])
def my_ip():
    """Return client's IP"""
    client_ip = request.headers.get('X-Forwarded-For', request.remote_addr).split(',')[0].strip()
    return jsonify({'ip': client_ip}), 200


@bp.route('/health', methods=['GET'])
def health_check():
    """Health check"""
    return jsonify({'status': 'ok', 'timestamp': datetime.utcnow().isoformat()}), 200

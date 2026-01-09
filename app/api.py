"""
License Manager - API Routes for License Validation
"""
from flask import Blueprint, request, jsonify
from datetime import datetime
from app import db
from app.models import License, LicenseActivation
import hashlib

bp = Blueprint('api', __name__)


def get_client_info():
    """Get client information from request"""
    return {
        'ip': request.remote_addr,
        'user_agent': request.headers.get('User-Agent'),
        'domain': request.headers.get('X-License-Domain'),
        'hardware_id': request.headers.get('X-Hardware-ID'),
    }


@bp.route('/validate', methods=['POST'])
def validate_license():
    """
    Validate a license key
    
    POST /api/validate
    Body: {"license_key": "XXXX-XXXX-XXXX-XXXX", "domain": "example.com", "hardware_id": "..."}
    
    Returns license info if valid, error if not
    """
    data = request.get_json() or {}
    license_key = data.get('license_key', '').upper().strip()
    domain = data.get('domain', '')
    hardware_id = data.get('hardware_id', '')
    
    if not license_key:
        return jsonify({
            'valid': False,
            'error': 'No license key provided',
            'error_code': 'MISSING_KEY'
        }), 400
    
    # Find license
    license = License.query.filter_by(license_key=license_key).first()
    
    if not license:
        return jsonify({
            'valid': False,
            'error': 'Invalid license key',
            'error_code': 'INVALID_KEY'
        }), 404
    
    # Check status
    if license.status == 'revoked':
        return jsonify({
            'valid': False,
            'error': 'License has been revoked',
            'error_code': 'REVOKED'
        }), 403
    
    if license.status == 'suspended':
        return jsonify({
            'valid': False,
            'error': 'License has been suspended',
            'error_code': 'SUSPENDED'
        }), 403
    
    # Check expiration
    if license.is_expired:
        return jsonify({
            'valid': False,
            'error': 'License has expired',
            'error_code': 'EXPIRED',
            'expired_at': license.expires_at.isoformat()
        }), 403
    
    # Check domain lock
    if license.domain and domain:
        if not domain.lower().endswith(license.domain.lower()):
            return jsonify({
                'valid': False,
                'error': 'License is not valid for this domain',
                'error_code': 'DOMAIN_MISMATCH'
            }), 403
    
    # Success - return license info
    return jsonify({
        'valid': True,
        'license': license.to_dict()
    })


@bp.route('/activate', methods=['POST'])
def activate_license():
    """
    Activate a license on a server
    
    POST /api/activate
    Body: {"license_key": "XXXX-XXXX-XXXX-XXXX", "domain": "example.com", "hardware_id": "..."}
    """
    data = request.get_json() or {}
    license_key = data.get('license_key', '').upper().strip()
    domain = data.get('domain', '')
    hardware_id = data.get('hardware_id', '')
    server_info = data.get('server_info', {})
    
    if not license_key:
        return jsonify({
            'success': False,
            'error': 'No license key provided',
            'error_code': 'MISSING_KEY'
        }), 400
    
    # Find license
    license = License.query.filter_by(license_key=license_key).first()
    
    if not license:
        return jsonify({
            'success': False,
            'error': 'Invalid license key',
            'error_code': 'INVALID_KEY'
        }), 404
    
    # Check if license is valid
    if not license.is_valid:
        return jsonify({
            'success': False,
            'error': f'License is {license.status}',
            'error_code': license.status.upper()
        }), 403
    
    # Check domain lock
    if license.domain and domain:
        if not domain.lower().endswith(license.domain.lower()):
            return jsonify({
                'success': False,
                'error': 'License is not valid for this domain',
                'error_code': 'DOMAIN_MISMATCH'
            }), 403
    
    # Check if already activated on this domain/hardware
    existing = LicenseActivation.query.filter_by(
        license_id=license.id,
        is_active=True
    ).filter(
        (LicenseActivation.domain == domain) |
        (LicenseActivation.hardware_id == hardware_id)
    ).first()
    
    if existing:
        # Update last check
        existing.last_check = datetime.utcnow()
        db.session.commit()
        
        return jsonify({
            'success': True,
            'message': 'Already activated',
            'license': license.to_dict(),
            'activation_id': existing.id
        })
    
    # Check max activations
    if license.current_activations >= license.max_activations:
        return jsonify({
            'success': False,
            'error': 'Maximum activations reached',
            'error_code': 'MAX_ACTIVATIONS',
            'max': license.max_activations,
            'current': license.current_activations
        }), 403
    
    # Create activation
    activation = LicenseActivation(
        license_id=license.id,
        domain=domain,
        ip_address=request.remote_addr,
        hardware_id=hardware_id,
        server_info=server_info
    )
    
    license.current_activations += 1
    if not license.activated_at:
        license.activated_at = datetime.utcnow()
    
    db.session.add(activation)
    db.session.commit()
    
    return jsonify({
        'success': True,
        'message': 'License activated',
        'license': license.to_dict(),
        'activation_id': activation.id
    })


@bp.route('/deactivate', methods=['POST'])
def deactivate_license():
    """
    Deactivate a license on a server
    
    POST /api/deactivate
    Body: {"license_key": "XXXX-XXXX-XXXX-XXXX", "activation_id": 123}
    """
    data = request.get_json() or {}
    license_key = data.get('license_key', '').upper().strip()
    activation_id = data.get('activation_id')
    
    if not license_key:
        return jsonify({
            'success': False,
            'error': 'No license key provided'
        }), 400
    
    license = License.query.filter_by(license_key=license_key).first()
    
    if not license:
        return jsonify({
            'success': False,
            'error': 'Invalid license key'
        }), 404
    
    # Find activation
    if activation_id:
        activation = LicenseActivation.query.filter_by(
            id=activation_id,
            license_id=license.id,
            is_active=True
        ).first()
    else:
        # Deactivate most recent
        activation = LicenseActivation.query.filter_by(
            license_id=license.id,
            is_active=True
        ).order_by(LicenseActivation.activated_at.desc()).first()
    
    if activation:
        activation.is_active = False
        activation.deactivated_at = datetime.utcnow()
        license.current_activations = max(0, license.current_activations - 1)
        db.session.commit()
        
        return jsonify({
            'success': True,
            'message': 'License deactivated'
        })
    
    return jsonify({
        'success': False,
        'error': 'No active activation found'
    }), 404


@bp.route('/heartbeat', methods=['POST'])
def heartbeat():
    """
    Periodic heartbeat to verify license is still valid
    
    POST /api/heartbeat
    Body: {"license_key": "XXXX-XXXX-XXXX-XXXX", "activation_id": 123}
    """
    data = request.get_json() or {}
    license_key = data.get('license_key', '').upper().strip()
    activation_id = data.get('activation_id')
    
    if not license_key:
        return jsonify({'valid': False, 'error': 'No license key'}), 400
    
    license = License.query.filter_by(license_key=license_key).first()
    
    if not license or not license.is_valid:
        return jsonify({
            'valid': False,
            'error': 'License invalid or expired'
        }), 403
    
    # Update last check time
    if activation_id:
        activation = LicenseActivation.query.filter_by(
            id=activation_id,
            license_id=license.id,
            is_active=True
        ).first()
        
        if activation:
            activation.last_check = datetime.utcnow()
            db.session.commit()
    
    return jsonify({
        'valid': True,
        'license': license.to_dict()
    })


@bp.route('/info/<license_key>')
def license_info(license_key):
    """
    Get public license info (limited details)
    
    GET /api/info/XXXX-XXXX-XXXX-XXXX
    """
    license = License.query.filter_by(license_key=license_key.upper()).first()
    
    if not license:
        return jsonify({'error': 'License not found'}), 404
    
    return jsonify({
        'valid': license.is_valid,
        'status': license.status,
        'tier': license.tier.name if license.tier else None,
        'expires_at': license.expires_at.isoformat() if license.expires_at else None
    })

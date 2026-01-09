"""
License Manager - Application Factory
"""
from flask import Flask, render_template
from flask_sqlalchemy import SQLAlchemy
from flask_login import LoginManager
from flask_wtf.csrf import CSRFProtect
from config import Config

db = SQLAlchemy()
login_manager = LoginManager()
login_manager.login_view = 'auth.login'
csrf = CSRFProtect()


def create_app(config_class=Config):
    app = Flask(__name__)
    app.config.from_object(config_class)
    
    # Initialize extensions
    db.init_app(app)
    login_manager.init_app(app)
    csrf.init_app(app)
    
    # User loader
    from app.models import AdminUser
    
    @login_manager.user_loader
    def load_user(user_id):
        return AdminUser.query.get(int(user_id))
    
    # Register blueprints
    from app.auth import bp as auth_bp
    app.register_blueprint(auth_bp, url_prefix='/auth')
    
    from app.admin import bp as admin_bp
    app.register_blueprint(admin_bp)
    
    from app.api import bp as api_bp
    app.register_blueprint(api_bp, url_prefix='/api')
    csrf.exempt(api_bp)  # API doesn't need CSRF
    
    # Create tables and seed data
    with app.app_context():
        db.create_all()
        seed_data()
    
    # Error handlers
    @app.errorhandler(404)
    def not_found(e):
        return render_template('errors/404.html'), 404
    
    @app.errorhandler(500)
    def server_error(e):
        return render_template('errors/500.html'), 500
    
    return app


def seed_data():
    """Seed initial data"""
    from app.models import AdminUser, Product, ProductTier
    
    # Create default admin if not exists
    if not AdminUser.query.filter_by(email='admin@example.com').first():
        admin = AdminUser(
            email='admin@example.com',
            name='Administrator',
            is_superadmin=True
        )
        admin.set_password('admin123')  # Change this!
        db.session.add(admin)
    
    # Create default product
    if not Product.query.filter_by(code='STAFF_SCHEDULER').first():
        product = Product(
            name='Staff Scheduler',
            code='STAFF_SCHEDULER',
            description='Complete staff scheduling and management system'
        )
        db.session.add(product)
        db.session.flush()
        
        # Create tiers
        tiers = [
            {
                'name': 'Starter',
                'code': 'starter',
                'price_monthly': 0,
                'price_yearly': 0,
                'max_users': 5,
                'features': {
                    'schedule': True,
                    'leave': False,
                    'tasks': False,
                    'board': False,
                    'finance': False,
                    'reports': False,
                },
                'sort_order': 1
            },
            {
                'name': 'Basic',
                'code': 'basic',
                'price_monthly': 29,
                'price_yearly': 290,
                'max_users': 25,
                'features': {
                    'schedule': True,
                    'leave': True,
                    'tasks': True,
                    'board': True,
                    'finance': False,
                    'reports': False,
                },
                'sort_order': 2
            },
            {
                'name': 'Professional',
                'code': 'pro',
                'price_monthly': 79,
                'price_yearly': 790,
                'max_users': 100,
                'features': {
                    'schedule': True,
                    'leave': True,
                    'tasks': True,
                    'board': True,
                    'finance': True,
                    'reports': True,
                },
                'sort_order': 3
            },
            {
                'name': 'Enterprise',
                'code': 'enterprise',
                'price_monthly': 199,
                'price_yearly': 1990,
                'max_users': 0,  # Unlimited
                'features': {
                    'schedule': True,
                    'leave': True,
                    'tasks': True,
                    'board': True,
                    'finance': True,
                    'reports': True,
                    'api_access': True,
                    'white_label': True,
                },
                'sort_order': 4
            },
        ]
        
        for tier_data in tiers:
            tier = ProductTier(product_id=product.id, **tier_data)
            db.session.add(tier)
    
    db.session.commit()

# app.py (Production Ready - Multi-Property Support)
import os
import base64
import re
import hashlib
from io import BytesIO
from datetime import datetime
from flask import Flask, render_template, request, redirect, Response, url_for, flash, session, jsonify, send_from_directory
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy import Integer, String, Float, Text, JSON, DateTime
from werkzeug.utils import secure_filename
from functools import wraps
import cloudinary
import cloudinary.uploader
import cloudinary.api
from dotenv import load_dotenv
import sys

load_dotenv()

app = Flask(__name__)

# ==================== Production Configuration ====================
app.config['SECRET_KEY'] = os.environ.get('SECRET_KEY', os.urandom(24).hex())

is_render_production = os.environ.get('RENDER', False)
is_https_required = os.environ.get('SESSION_COOKIE_SECURE', str(is_render_production)).lower() == 'true'
app.config['SESSION_COOKIE_SECURE'] = is_https_required
app.config['SESSION_COOKIE_HTTPONLY'] = True
app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'
app.config['PERMANENT_SESSION_LIFETIME'] = 86400
app.config['MAX_CONTENT_LENGTH'] = 50 * 1024 * 1024

# ==================== Database Configuration ====================
def get_database_url():
    database_url = os.environ.get('DATABASE_URL')
    if database_url:
        if database_url.startswith('postgres://'):
            database_url = database_url.replace('postgres://', 'postgresql://', 1)
        return database_url

    use_sqlite = os.environ.get('USE_SQLITE', 'False').lower() == 'true'
    if use_sqlite:
        return f"sqlite:///{os.environ.get('SQLITE_PATH', 'house_rental.db')}"

    postgres_user = os.environ.get('POSTGRES_USER', 'postgres')
    postgres_password = os.environ.get('POSTGRES_PASSWORD', '')
    postgres_host = os.environ.get('POSTGRES_HOST', 'localhost')
    postgres_port = os.environ.get('POSTGRES_PORT', '5432')
    postgres_db = os.environ.get('POSTGRES_DB', 'house_rental_db')

    if not postgres_password:
        return 'sqlite:///house_rental.db'

    return f'postgresql://{postgres_user}:{postgres_password}@{postgres_host}:{postgres_port}/{postgres_db}'

app.config['SQLALCHEMY_DATABASE_URI'] = get_database_url()
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

if app.config['SQLALCHEMY_DATABASE_URI'].startswith('sqlite'):
    app.config['SQLALCHEMY_ENGINE_OPTIONS'] = {
        'pool_size': 10, 'pool_recycle': 300, 'pool_pre_ping': True,
        'connect_args': {'check_same_thread': False}
    }
else:
    app.config['SQLALCHEMY_ENGINE_OPTIONS'] = {
        'pool_size': 10, 'pool_recycle': 300, 'pool_pre_ping': True
    }

# ==================== Cloudinary Configuration ====================
def configure_cloudinary():
    cloud_name = os.environ.get('CLOUDINARY_CLOUD_NAME')
    api_key = os.environ.get('CLOUDINARY_API_KEY')
    api_secret = os.environ.get('CLOUDINARY_API_SECRET')
    if all([cloud_name, api_key, api_secret]):
        try:
            cloudinary.config(cloud_name=cloud_name, api_key=api_key, api_secret=api_secret, secure=True)
            cloudinary.api.ping()
            print("✅ Cloudinary configured", file=sys.stderr)
            return True
        except Exception as e:
            print(f"⚠️ Cloudinary error: {e}", file=sys.stderr)
            return False
    return False

CLOUDINARY_CONFIGURED = configure_cloudinary()

# ==================== Database Models ====================
class Base(DeclarativeBase):
    pass

db = SQLAlchemy(model_class=Base)
db.init_app(app)

class Landlord(db.Model):
    __tablename__ = 'landlords'
    id = db.Column(db.Integer, primary_key=True)
    phone = db.Column(db.String(20), unique=True, nullable=False)
    name = db.Column(db.String(100), nullable=False)
    district = db.Column(db.String(100), nullable=False)
    town = db.Column(db.String(100), nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    houses = db.relationship('House', backref='landlord', lazy=True, cascade='all, delete-orphan')
    properties = db.relationship('Property', backref='owner', lazy=True, cascade='all, delete-orphan')

    def set_password(self, password):
        self.password_hash = hashlib.sha256(password.encode()).hexdigest()

    def check_password(self, password):
        return self.password_hash == hashlib.sha256(password.encode()).hexdigest()

    def to_dict(self):
        return {'id': self.id, 'phone': self.phone, 'name': self.name,
                'district': self.district, 'town': self.town}

    @property
    def slug(self):
        safe_name = re.sub(r'[^a-zA-Z0-9]+', '-', self.name or '').strip('-').lower()
        safe_name = safe_name[:60] or 'landlord'
        return f"{safe_name}-{self.id}"


class House(db.Model):
    """Legacy model — kept for existing houses for rent"""
    __tablename__ = 'houses'
    id = db.Column(db.Integer, primary_key=True)
    landlord_phone = db.Column(db.String(20), db.ForeignKey('landlords.phone', ondelete='CASCADE'), nullable=False)
    house_name = db.Column(db.String(100), nullable=False)
    district = db.Column(db.String(100), nullable=False)
    town = db.Column(db.String(100), nullable=False)
    description = db.Column(db.Text, nullable=False)
    rent_price = db.Column(db.Float, nullable=False)
    bedrooms = db.Column(db.Integer, default=1)
    bathrooms = db.Column(db.Integer, default=1)
    status = db.Column(db.String(20), default='available')
    latitude = db.Column(db.Float, nullable=True)
    longitude = db.Column(db.Float, nullable=True)
    image_urls = db.Column(db.JSON, default=list)
    video_url = db.Column(db.String(500), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    def to_dict(self):
        return {
            'id': self.id, 'house_name': self.house_name, 'district': self.district,
            'town': self.town, 'description': self.description, 'rent_price': self.rent_price,
            'bedrooms': self.bedrooms, 'bathrooms': self.bathrooms, 'status': self.status,
            'latitude': self.latitude, 'longitude': self.longitude,
            'image_urls': self.image_urls, 'video_url': self.video_url,
            'landlord_name': self.landlord.name if self.landlord else None,
            'landlord_phone': self.landlord_phone
        }


class Property(db.Model):
    """
    Unified model for ALL property types:
      - house_rent  → House for Rent
      - house_sale  → House for Sale
      - land_sale   → Land for Sale
      - space_let   → Space to Let (shops, event spaces, etc.)
    """
    __tablename__ = 'properties'
    id = db.Column(db.Integer, primary_key=True)
    landlord_phone = db.Column(db.String(20), db.ForeignKey('landlords.phone', ondelete='CASCADE'), nullable=False)

    # Discriminator
    property_type = db.Column(db.String(30), nullable=False, index=True)

    # Common fields
    title = db.Column(db.String(150), nullable=False)
    description = db.Column(db.Text, nullable=False)
    district = db.Column(db.String(100), nullable=False)
    town = db.Column(db.String(100), nullable=False)
    price = db.Column(db.Float, nullable=False)
    price_label = db.Column(db.String(30), default='UGX')  # e.g. UGX, USD, per month

    # House-specific
    bedrooms = db.Column(db.Integer, nullable=True)
    bathrooms = db.Column(db.Integer, nullable=True)
    furnished = db.Column(db.Boolean, default=False)

    # Land-specific
    size = db.Column(db.String(100), nullable=True)       # e.g. "50x100 ft"
    tenure = db.Column(db.String(100), nullable=True)      # Freehold / Leasehold / Mailo

    # Space-to-let-specific
    space_type = db.Column(db.String(100), nullable=True)  # shop, event, warehouse, office
    lease_terms = db.Column(db.String(200), nullable=True)

    # Shared
    status = db.Column(db.String(20), default='available')
    latitude = db.Column(db.Float, nullable=True)
    longitude = db.Column(db.Float, nullable=True)
    image_urls = db.Column(db.JSON, default=list)
    video_url = db.Column(db.String(500), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    PROPERTY_TYPES = {
        'house_rent': 'House for Rent',
        'house_sale': 'House for Sale',
        'land_sale': 'Land for Sale',
        'space_let': 'Space to Let',
    }

    @property
    def property_type_label(self):
        return self.PROPERTY_TYPES.get(self.property_type, self.property_type)

    def to_dict(self):
        return {
            'id': self.id, 'property_type': self.property_type,
            'title': self.title, 'description': self.description,
            'district': self.district, 'town': self.town,
            'price': self.price, 'bedrooms': self.bedrooms,
            'bathrooms': self.bathrooms, 'size': self.size,
            'tenure': self.tenure, 'space_type': self.space_type,
            'status': self.status, 'image_urls': self.image_urls,
            'video_url': self.video_url, 'landlord_phone': self.landlord_phone,
        }


# ==================== Helpers ====================
def login_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if 'landlord_phone' not in session:
            flash('Please login first', 'warning')
            return redirect(url_for('landlord_login'))
        return f(*args, **kwargs)
    return decorated_function


def upload_to_cloudinary(file, folder='house_images'):
    if not CLOUDINARY_CONFIGURED:
        flash('Cloudinary is not configured.', 'error')
        return None
    try:
        file.seek(0, os.SEEK_END)
        size = file.tell()
        file.seek(0)
        if folder == 'house_videos' and size > 50 * 1024 * 1024:
            flash('Video too large (max 50MB).', 'error')
            return None
        if folder == 'house_images' and size > 10 * 1024 * 1024:
            flash('Image too large (max 10MB).', 'error')
            return None
        result = cloudinary.uploader.upload(
            file, folder=folder, resource_type='auto',
            allowed_formats=['jpg', 'jpeg', 'png', 'gif', 'mp4', 'mov', 'avi']
        )
        return result['secure_url']
    except Exception as e:
        print(f"Cloudinary upload error: {e}", file=sys.stderr)
        flash(f'Upload failed: {str(e)}', 'error')
        return None


def delete_from_cloudinary(url):
    if not CLOUDINARY_CONFIGURED or not url:
        return False
    try:
        parts = url.split('/')
        filename = parts[-1].split('.')[0]
        folder = parts[-2] if len(parts) > 2 else ''
        public_id = f"{folder}/{filename}" if folder else filename
        result = cloudinary.uploader.destroy(public_id, resource_type='auto')
        return result.get('result') == 'ok'
    except Exception as e:
        print(f"Cloudinary delete error: {e}", file=sys.stderr)
        return False


def get_cloudinary_status():
    return {'configured': CLOUDINARY_CONFIGURED,
            'cloud_name': os.environ.get('CLOUDINARY_CLOUD_NAME') if CLOUDINARY_CONFIGURED else None}


# ==================== Public Routes ====================

@app.route('/')
def index():
    """Home page — shows the most recent properties of ALL types."""
    properties = Property.query.order_by(Property.created_at.desc()).limit(24).all()
    houses = House.query.order_by(House.created_at.desc()).limit(12).all()
    return render_template('index.html', properties=properties, houses=houses,
                           cloudinary_status=get_cloudinary_status())


@app.route('/cloudinary-status')
def cloudinary_status():
    return jsonify(get_cloudinary_status())



@app.route('/search-landlord')
def search_landlord():
    q = request.args.get('q', '').strip()
    results = []
    if q:
        results = (Landlord.query
                   .filter(db.or_(
                       Landlord.name.ilike(f'%{q}%'),
                       Landlord.phone.ilike(f'%{q}%'),
                       Landlord.town.ilike(f'%{q}%'),
                       Landlord.district.ilike(f'%{q}%'),
                   ))
                   .order_by(Landlord.name.asc())
                   .limit(30).all())
    return render_template('search_landlord.html', q=q, results=results)


# ==================== Auth Routes ====================

@app.route('/landlord/register', methods=['GET', 'POST'])
def register_landlord():
    if request.method == 'POST':
        phone = request.form.get('phone')
        password = request.form.get('password')
        confirm_password = request.form.get('confirm_password')

        if not password or len(password) < 6:
            flash('Password must be at least 6 characters long', 'error')
            return redirect(url_for('register_landlord'))
        if password != confirm_password:
            flash('Passwords do not match', 'error')
            return redirect(url_for('register_landlord'))
        if Landlord.query.filter_by(phone=phone).first():
            flash('Phone number already registered!', 'warning')
            return redirect(url_for('landlord_login'))

        landlord = Landlord(
            phone=phone, name=request.form.get('name'),
            district=request.form.get('district'), town=request.form.get('town')
        )
        landlord.set_password(password)
        db.session.add(landlord)
        db.session.commit()

        session['landlord_phone'] = phone
        session['landlord_name'] = landlord.name
        flash('Registration successful!', 'success')
        return redirect(url_for('dashboard'))

    return render_template('register_landlord.html')


@app.route('/landlord/login', methods=['GET', 'POST'])
def landlord_login():
    if request.method == 'POST':
        phone = request.form.get('phone')
        password = request.form.get('password')
        landlord = Landlord.query.filter_by(phone=phone).first()
        if landlord and landlord.check_password(password):
            session.permanent = True
            session['landlord_phone'] = phone
            session['landlord_name'] = landlord.name
            flash(f'Welcome back {landlord.name}!', 'success')
            return redirect(url_for('dashboard'))
        flash('Invalid phone number or password', 'error')
    return render_template('login.html')


@app.route('/logout')
def logout():
    session.clear()
    flash('Logged out successfully', 'success')
    return redirect(url_for('index'))


# ==================== Dashboard (includes ALL property types) ====================

@app.route('/dashboard')
@login_required
def dashboard():
    landlord = Landlord.query.filter_by(phone=session['landlord_phone']).first()
    if not landlord:
        session.clear()
        flash('Session expired. Please login again.', 'error')
        return redirect(url_for('landlord_login'))

    # All properties for this landlord (new unified model)
    properties = Property.query.filter_by(landlord_phone=landlord.phone)\
                              .order_by(Property.created_at.desc()).all()

    # Legacy houses (for houses for rent created before this change)
    houses = House.query.filter_by(landlord_phone=landlord.phone)\
                        .order_by(House.created_at.desc()).all()

    # Group properties by type for dashboard
    grouped = {
        'house_rent': [p for p in properties if p.property_type == 'house_rent'],
        'house_sale': [p for p in properties if p.property_type == 'house_sale'],
        'land_sale':  [p for p in properties if p.property_type == 'land_sale'],
        'space_let':  [p for p in properties if p.property_type == 'space_let'],
    }

    return render_template('dashboard.html', landlord=landlord,
                           properties=properties, grouped=grouped,
                           houses=houses, cloudinary_status=get_cloudinary_status())


# ==================== Profile ====================

@app.route('/profile', methods=['GET', 'POST'])
@login_required
def profile():
    landlord = Landlord.query.filter_by(phone=session['landlord_phone']).first()
    if request.method == 'POST':
        landlord.name = request.form.get('name')
        landlord.district = request.form.get('district')
        landlord.town = request.form.get('town')
        new_password = request.form.get('new_password')
        if new_password:
            if len(new_password) < 6:
                flash('Password must be at least 6 characters long', 'error')
                return redirect(url_for('profile'))
            landlord.set_password(new_password)
            flash('Password updated successfully!', 'success')
        db.session.commit()
        session['landlord_name'] = landlord.name
        flash('Profile updated successfully!', 'success')
        return redirect(url_for('dashboard'))
    return render_template('profile.html', landlord=landlord)



#===riute that enables the change of phone number of a registered user=============

@app.route('/profile/change-phone', methods=['GET', 'POST'])
@login_required
def change_phone():
    landlord = Landlord.query.filter_by(phone=session['landlord_phone']).first()
    if not landlord:
        session.clear()
        flash('Session expired. Please login again.', 'error')
        return redirect(url_for('landlord_login'))

    if request.method == 'POST':
        new_phone = (request.form.get('new_phone') or '').strip()
        confirm_phone = (request.form.get('confirm_phone') or '').strip()
        current_password = request.form.get('current_password') or ''

        # --- Validation ---
        if not new_phone:
            flash('Please enter a new phone number.', 'error')
            return redirect(url_for('change_phone'))
        if not re.match(r'^\+?[0-9]{10,15}$', re.sub(r'[\s\-]', '', new_phone)):
            flash('Please enter a valid phone number (10–15 digits).', 'error')
            return redirect(url_for('change_phone'))
        if new_phone != confirm_phone:
            flash('Phone numbers do not match.', 'error')
            return redirect(url_for('change_phone'))
        if new_phone == landlord.phone:
            flash('New phone number is the same as the current one.', 'info')
            return redirect(url_for('profile'))
        if not landlord.check_password(current_password):
            flash('Current password is incorrect.', 'error')
            return redirect(url_for('change_phone'))
        if Landlord.query.filter_by(phone=new_phone).first():
            flash('That phone number is already registered to another account.', 'error')
            return redirect(url_for('change_phone'))

        old_phone = landlord.phone
        try:
            # 1. Update the landlord's phone
            landlord.phone = new_phone

            # 2. Cascade to child records (since phone is the FK)
            House.query.filter_by(landlord_phone=old_phone).update(
                {'landlord_phone': new_phone})
            Property.query.filter_by(landlord_phone=old_phone).update(
                {'landlord_phone': new_phone})

            db.session.commit()

            # 3. Update the session so the user stays logged in
            session['landlord_phone'] = new_phone
            session['landlord_name'] = landlord.name

            flash('Phone number updated successfully! Use the new number to log in next time.', 'success')
            return redirect(url_for('profile'))
        except Exception as e:
            db.session.rollback()
            flash(f'Error updating phone number: {str(e)}', 'error')
            return redirect(url_for('change_phone'))

    return render_template('change_phone.html', landlord=landlord)

# ==================== Legacy House Routes (kept intact) ====================

@app.route('/house/add', methods=['GET', 'POST'])
@login_required
def add_house():
    # (unchanged — kept for backwards compatibility)
    # Redirects user to the new unified property registration form
    flash('Please use the new property registration form.', 'info')
    return redirect(url_for('add_property', ptype='house_rent'))


@app.route('/house/<int:house_id>')
def house_detail(house_id):
    house = House.query.get_or_404(house_id)
    landlord = Landlord.query.filter_by(phone=house.landlord_phone).first()
    more = (House.query
            .filter(House.landlord_phone == house.landlord_phone,
                    House.id != house.id,
                    House.status == 'available')
            .order_by(House.created_at.desc())
            .limit(6).all())
    return render_template('detail.html', house=house, landlord=landlord, more=more)



@app.route('/house/edit/<int:house_id>', methods=['GET', 'POST'])
@login_required
def edit_house(house_id):
    house = House.query.get_or_404(house_id)
    if house.landlord_phone != session['landlord_phone']:
        flash('Permission denied', 'error')
        return redirect(url_for('dashboard'))
    if request.method == 'POST':
        try:
            house.house_name = request.form.get('house_name')
            house.district = request.form.get('district')
            house.town = request.form.get('town')
            house.description = request.form.get('description')
            house.rent_price = float(request.form.get('rent_price'))
            house.bedrooms = int(request.form.get('bedrooms'))
            house.bathrooms = int(request.form.get('bathrooms'))
            house.status = request.form.get('status')
            house.latitude = float(request.form.get('latitude')) if request.form.get('latitude') else None
            house.longitude = float(request.form.get('longitude')) if request.form.get('longitude') else None

            new_images = []
            for i in range(1, 5):
                file = request.files.get(f'image{i}')
                if file and file.filename:
                    url = upload_to_cloudinary(file, 'house_images')
                    if url:
                        new_images.append(url)
            if new_images:
                for old_url in house.image_urls:
                    delete_from_cloudinary(old_url)
                house.image_urls = new_images

            video_file = request.files.get('video')
            if video_file and video_file.filename:
                if house.video_url:
                    delete_from_cloudinary(house.video_url)
                video_url = upload_to_cloudinary(video_file, 'house_videos')
                if video_url:
                    house.video_url = video_url

            db.session.commit()
            flash('House updated successfully!', 'success')
            return redirect(url_for('dashboard'))
        except Exception as e:
            db.session.rollback()
            flash(f'Error updating house: {str(e)}', 'error')
    return render_template('edit_house.html', house=house, cloudinary_status=get_cloudinary_status())


@app.route('/house/delete/<int:house_id>')
@login_required
def delete_house(house_id):
    house = House.query.get_or_404(house_id)
    if house.landlord_phone != session['landlord_phone']:
        flash('Permission denied', 'error')
        return redirect(url_for('dashboard'))
    try:
        for image_url in house.image_urls or []:
            delete_from_cloudinary(image_url)
        if house.video_url:
            delete_from_cloudinary(house.video_url)
        db.session.delete(house)
        db.session.commit()
        flash('House deleted successfully', 'success')
    except Exception as e:
        db.session.rollback()
        flash(f'Error deleting house: {str(e)}', 'error')
    return redirect(url_for('dashboard'))


# ==================== NEW: Unified Property Registration ====================

PROPERTY_TYPES = Property.PROPERTY_TYPES


@app.route('/property/add', methods=['GET', 'POST'])
@app.route('/property/add/<ptype>', methods=['GET', 'POST'])
@login_required
def add_property(ptype=None):
    """
    Unified form used to register any property type.
    URL can be /property/add or /property/add/house_sale etc.
    Form can also pick the type via radio buttons.
    """
    if not CLOUDINARY_CONFIGURED:
        flash('⚠️ Cloudinary is not configured. Image upload will not work.', 'warning')

    selected_type = ptype or request.form.get('property_type', 'house_rent')
    if selected_type not in PROPERTY_TYPES:
        selected_type = 'house_rent'

    if request.method == 'POST':
        # ---- Handle images ----
        image_urls = []
        for i in range(1, 5):
            file = request.files.get(f'image{i}')
            if file and file.filename:
                url = upload_to_cloudinary(file, 'house_images')
                if url:
                    image_urls.append(url)

        for i in range(1, 10):
            captured = request.form.get(f'captured_image_{i}')
            if captured:
                try:
                    img_data = re.sub('^data:image/.+;base64,', '', captured)
                    img_bytes = base64.b64decode(img_data)
                    url = upload_to_cloudinary(BytesIO(img_bytes), 'house_images')
                    if url:
                        image_urls.append(url)
                except Exception as e:
                    print(f"Captured image error: {e}", file=sys.stderr)

        if len(image_urls) < 4:
            flash(f'Please provide at least 4 images. Uploaded: {len(image_urls)}', 'error')
            return redirect(url_for('add_property', ptype=selected_type))

        # ---- Video ----
        video_url = None
        video_file = request.files.get('video')
        if video_file and video_file.filename:
            video_url = upload_to_cloudinary(video_file, 'house_videos')

        try:
            prop = Property(
                landlord_phone=session['landlord_phone'],
                property_type=selected_type,
                title=request.form.get('title', '').strip(),
                description=request.form.get('description', '').strip(),
                district=request.form.get('district', '').strip(),
                town=request.form.get('town', '').strip(),
                price=float(request.form.get('price') or 0),
                price_label=request.form.get('price_label', 'UGX'),
                latitude=float(request.form.get('latitude')) if request.form.get('latitude') else None,
                longitude=float(request.form.get('longitude')) if request.form.get('longitude') else None,
                image_urls=image_urls,
                video_url=video_url,
            )

            # Type-specific fields
            if selected_type in ('house_rent', 'house_sale'):
                prop.bedrooms = int(request.form.get('bedrooms') or 0) or None
                prop.bathrooms = int(request.form.get('bathrooms') or 0) or None
                prop.furnished = request.form.get('furnished') == 'on'
            elif selected_type == 'land_sale':
                prop.size = request.form.get('size')
                prop.tenure = request.form.get('tenure')
            elif selected_type == 'space_let':
                prop.space_type = request.form.get('space_type')
                prop.lease_terms = request.form.get('lease_terms')

            db.session.add(prop)
            db.session.commit()
            flash(f'{PROPERTY_TYPES[selected_type]} registered successfully!', 'success')
            return redirect(url_for('dashboard'))
        except Exception as e:
            db.session.rollback()
            flash(f'Error saving property: {str(e)}', 'error')
            return redirect(url_for('add_property', ptype=selected_type))

    return render_template('add_property.html',
                           property_types=PROPERTY_TYPES,
                           selected_type=selected_type,
                           cloudinary_status=get_cloudinary_status())


@app.route('/property/<int:pid>')
def property_detail(pid):
    prop = Property.query.get_or_404(pid)
    landlord = Landlord.query.filter_by(phone=prop.landlord_phone).first()
    more = (Property.query
            .filter(Property.landlord_phone == prop.landlord_phone,
                    Property.id != prop.id,
                    Property.status == 'available')
            .order_by(Property.created_at.desc())
            .limit(6).all())
    return render_template('property_detail.html', prop=prop, landlord=landlord, more=more)


@app.route('/property/<int:pid>/edit', methods=['GET', 'POST'])
@login_required
def edit_property(pid):
    prop = Property.query.get_or_404(pid)
    if prop.landlord_phone != session['landlord_phone']:
        flash('Permission denied', 'error')
        return redirect(url_for('dashboard'))

    if request.method == 'POST':
        try:
            prop.title = request.form.get('title', '').strip()
            prop.description = request.form.get('description', '').strip()
            prop.district = request.form.get('district', '').strip()
            prop.town = request.form.get('town', '').strip()
            prop.price = float(request.form.get('price') or 0)
            prop.price_label = request.form.get('price_label', 'UGX')
            prop.status = request.form.get('status', 'available')

            if prop.property_type in ('house_rent', 'house_sale'):
                prop.bedrooms = int(request.form.get('bedrooms') or 0) or None
                prop.bathrooms = int(request.form.get('bathrooms') or 0) or None
                prop.furnished = request.form.get('furnished') == 'on'
            elif prop.property_type == 'land_sale':
                prop.size = request.form.get('size')
                prop.tenure = request.form.get('tenure')
            elif prop.property_type == 'space_let':
                prop.space_type = request.form.get('space_type')
                prop.lease_terms = request.form.get('lease_terms')

            new_images = []
            for i in range(1, 5):
                file = request.files.get(f'image{i}')
                if file and file.filename:
                    url = upload_to_cloudinary(file, 'house_images')
                    if url:
                        new_images.append(url)
            if new_images:
                for old_url in prop.image_urls or []:
                    delete_from_cloudinary(old_url)
                prop.image_urls = new_images

            video_file = request.files.get('video')
            if video_file and video_file.filename:
                if prop.video_url:
                    delete_from_cloudinary(prop.video_url)
                vu = upload_to_cloudinary(video_file, 'house_videos')
                if vu:
                    prop.video_url = vu

            db.session.commit()
            flash('Property updated successfully!', 'success')
            return redirect(url_for('dashboard'))
        except Exception as e:
            db.session.rollback()
            flash(f'Error updating property: {str(e)}', 'error')

    return render_template('edit_property.html', prop=prop,
                           property_types=PROPERTY_TYPES,
                           cloudinary_status=get_cloudinary_status())


@app.route('/property/<int:pid>/delete')
@login_required
def delete_property(pid):
    prop = Property.query.get_or_404(pid)
    if prop.landlord_phone != session['landlord_phone']:
        flash('Permission denied', 'error')
        return redirect(url_for('dashboard'))
    try:
        for image_url in prop.image_urls or []:
            delete_from_cloudinary(image_url)
        if prop.video_url:
            delete_from_cloudinary(prop.video_url)
        db.session.delete(prop)
        db.session.commit()
        flash('Property deleted successfully', 'success')
    except Exception as e:
        db.session.rollback()
        flash(f'Error deleting property: {str(e)}', 'error')
    return redirect(url_for('dashboard'))


@app.route('/property/<int:pid>/status/<status>')
@login_required
def update_property_status(pid, status):
    prop = Property.query.get_or_404(pid)
    if prop.landlord_phone != session['landlord_phone']:
        flash('Permission denied', 'error')
        return redirect(url_for('dashboard'))
    if status in ('available', 'taken', 'sold'):
        prop.status = status
        db.session.commit()
        flash(f'Status updated to {status}.', 'success')
    return redirect(url_for('dashboard'))


# ==================== Public Browse Routes ====================

@app.route('/houses-for-rent')
def houses_for_rent():
    items = Property.query.filter_by(property_type='house_rent')\
                          .order_by(Property.created_at.desc()).all()
    return render_template('listing.html', items=items,
                           heading='Houses for Rent',
                           property_type='house_rent')


@app.route('/houses-for-sale')
def houses_for_sale():
    items = Property.query.filter_by(property_type='house_sale')\
                          .order_by(Property.created_at.desc()).all()
    return render_template('listing.html', items=items,
                           heading='Houses for Sale',
                           property_type='house_sale')


@app.route('/land-for-sale')
def land_for_sale():
    items = Property.query.filter_by(property_type='land_sale')\
                          .order_by(Property.created_at.desc()).all()
    return render_template('listing.html', items=items,
                           heading='Land for Sale',
                           property_type='land_sale')


@app.route('/spaces-to-let')
def spaces_to_let():
    items = Property.query.filter_by(property_type='space_let')\
                          .order_by(Property.created_at.desc()).all()
    return render_template('listing.html', items=items,
                           heading='Spaces to Let',
                           property_type='space_let')


@app.route('/shops-for-rent')
def shops_for_rent():
    items = Property.query.filter_by(property_type='space_let')\
                          .filter(Property.space_type.ilike('%shop%'))\
                          .order_by(Property.created_at.desc()).all()
    return render_template('listing.html', items=items,
                           heading='Shops for Rent',
                           property_type='space_let')


@app.route('/function-spaces')
def function_spaces():
    items = Property.query.filter_by(property_type='space_let')\
                          .filter(Property.space_type.ilike('%event%'))\
                          .order_by(Property.created_at.desc()).all()
    return render_template('listing.html', items=items,
                           heading='Function Spaces',
                           property_type='space_let')


@app.route('/contact')
def contact_us():
    return render_template('index.html')


@app.route('/about_us')
def about_us():
    return render_template('about.html')



@app.route("/diaspora")
def diaspora():
    return render_template("diaspora.html")


# ==================== Public Landlord Profiles ====================

@app.route('/landlord/<int:landlord_id>')
@app.route('/landlord/<int:landlord_id>/<slug>')
def landlord_profile(landlord_id, slug=None):
    """
    Public profile page for a registered landlord.
    Accessible at /landlord/<id> or the SEO-friendly /landlord/<id>/<slug>.
    """
    landlord = Landlord.query.get_or_404(landlord_id)

    # If a slug was supplied but doesn't match, redirect to the canonical URL
    if slug is not None and slug != landlord.slug:
        return redirect(url_for('landlord_profile',
                                landlord_id=landlord.id,
                                slug=landlord.slug), code=301)

    # If no slug was supplied, redirect to the canonical slugged URL
    if slug is None:
        return redirect(url_for('landlord_profile',
                                landlord_id=landlord.id,
                                slug=landlord.slug), code=301)

    properties = (Property.query
                  .filter_by(landlord_phone=landlord.phone)
                  .filter(Property.status == 'available')
                  .order_by(Property.created_at.desc())
                  .all())

    houses = (House.query
              .filter_by(landlord_phone=landlord.phone)
              .filter(House.status == 'available')
              .order_by(House.created_at.desc())
              .all())

    grouped = {
        'house_rent': [p for p in properties if p.property_type == 'house_rent'],
        'house_sale': [p for p in properties if p.property_type == 'house_sale'],
        'land_sale':  [p for p in properties if p.property_type == 'land_sale'],
        'space_let':  [p for p in properties if p.property_type == 'space_let'],
    }

    return render_template('landlord_profile.html',
                           landlord=landlord,
                           properties=properties,
                           grouped=grouped,
                           houses=houses)


# ==================== Video Tour ====================
TOUR_WHATSAPP_NUMBER = os.environ.get('TOUR_WHATSAPP_NUMBER', '256703446623')


@app.route('/request-video-tour', methods=['GET'])
def request_tour_form():
    return render_template('request_tour.html')


@app.route('/request-video-tour', methods=['POST'])
def request_video_tour():
    whatsapp_phone = request.form.get('whatsapp_phone', '').strip()
    if not whatsapp_phone:
        flash('Please enter your WhatsApp phone number.', 'error')
        return redirect(url_for('request_tour_form'))
    clean_phone = re.sub(r'[\s\-]', '', whatsapp_phone)
    if not re.match(r'^\+?[0-9]{10,15}$', clean_phone):
        flash('Please enter a valid phone number.', 'error')
        return redirect(url_for('request_tour_form'))
    message = (f"Hello househuntug! I would like to request a LIVE VIDEO TOUR.\n\n"
               f"My WhatsApp number is: {whatsapp_phone}\n\n"
               f"Please contact me to arrange the tour. Thank you!")
    from urllib.parse import quote
    return redirect(f"https://wa.me/{TOUR_WHATSAPP_NUMBER}?text={quote(message)}")


# ==================== SEO ====================
@app.route('/sitemap.xml')
def sitemap():
    pages = ['index', 'houses_for_rent', 'houses_for_sale', 'land_for_sale',
             'spaces_to_let', 'contact_us']
    xml = ['<?xml version="1.0" encoding="UTF-8"?>',
           '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    for page in pages:
        xml.append(f'<url><loc>{url_for(page, _external=True)}</loc></url>')
    # Add public landlord profiles
    for landlord in Landlord.query.all():
        profile_url = url_for('landlord_profile',
                              landlord_id=landlord.id,
                              slug=landlord.slug,
                              _external=True)
        xml.append(f'<url><loc>{profile_url}</loc></url>')
    xml.append('</urlset>')
    return Response('\n'.join(xml), mimetype='application/xml')

@app.route('/robots.txt')
def robots():
    return send_from_directory('.', 'robots.txt')


# ==================== Error Handlers ====================
@app.errorhandler(404)
def not_found_error(error):
    return render_template('404.html'), 404


@app.errorhandler(500)
def internal_error(error):
    db.session.rollback()
    return render_template('500.html'), 500


@app.errorhandler(413)
def too_large_error(error):
    flash('File too large. Maximum file size is 50MB.', 'error')
    return redirect(request.url), 413


# ==================== Context Processors ====================
@app.context_processor
def utility_processor():
    def get_unique_towns():
        towns_h = db.session.query(House.town).distinct().all()
        towns_p = db.session.query(Property.town).distinct().all()
        return sorted({t[0] for t in towns_h + towns_p if t[0]})

    def get_unique_districts():
        d_h = db.session.query(House.district).distinct().all()
        d_p = db.session.query(Property.district).distinct().all()
        return sorted({d[0] for d in d_h + d_p if d[0]})

    def cloudinary_configured():
        return CLOUDINARY_CONFIGURED

    def landlord_url(landlord):
        return url_for('landlord_profile',
                       landlord_id=landlord.id,
                       slug=landlord.slug,
                       _external=True)

    return dict(get_unique_towns=get_unique_towns,
                get_unique_districts=get_unique_districts,
                cloudinary_configured=cloudinary_configured,
                landlord_url=landlord_url,
                PROPERTY_TYPES=PROPERTY_TYPES)


# ==================== DB Init ====================
def init_db():
    try:
        with app.app_context():
            db.create_all()
            print("✅ Database tables created successfully!", file=sys.stderr)
    except Exception as e:
        print(f"❌ Database initialization error: {e}", file=sys.stderr)
        raise

init_db()

if __name__ == '__main__':
    port = int(os.environ.get('PORT', 5000))
    debug_mode = os.environ.get('FLASK_DEBUG', 'False').lower() == 'true'
    app.run(host='0.0.0.0', port=port, debug=debug_mode)

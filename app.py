# app.py (Production Ready for Render Deployment & Local Development)
import os
import base64
import re
import hashlib
from io import BytesIO
from datetime import datetime
from flask import Flask, render_template, request, redirect,Response, url_for, flash, session, jsonify,send_from_directory
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy import Integer, String, Float, Text, JSON, DateTime#
from werkzeug.utils import secure_filename
from functools import wraps
import cloudinary
import cloudinary.uploader
import cloudinary.api
from dotenv import load_dotenv
import sys
  

# Load environment variables
load_dotenv()

# Initialize Flask app
app = Flask(__name__)

# ==================== Production Configuration ====================
# Secret key - use environment variable in production
app.config['SECRET_KEY'] = os.environ.get('SECRET_KEY', os.urandom(24).hex())

# ==================== ENVIRONMENT DETECTION FOR SESSION CONFIGURATION ====================
# Detect if we're running on Render (production) or locally
# Render automatically sets the RENDER environment variable
is_render_production = os.environ.get('RENDER', False)
is_https_required = os.environ.get('SESSION_COOKIE_SECURE', str(is_render_production)).lower() == 'true'

# Session configuration - automatically handle secure cookies based on environment
app.config['SESSION_COOKIE_SECURE'] = is_https_required
app.config['SESSION_COOKIE_HTTPONLY'] = True
app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'
app.config['PERMANENT_SESSION_LIFETIME'] = 86400  # 24 hours

# Print environment info for debugging
if app.config['SESSION_COOKIE_SECURE']:
    if not is_render_production:
        print(f"⚠️  WARNING: SESSION_COOKIE_SECURE=true but not running on Render!", file=sys.stderr)
        print(f"   Sessions may not work on HTTP. Set SESSION_COOKIE_SECURE=false for local dev.", file=sys.stderr)
    else:
        print(f"✅ Running in production mode (HTTPS secure cookies enabled)", file=sys.stderr)
else:
    if is_render_production:
        print(f"⚠️  WARNING: Running on Render but SESSION_COOKIE_SECURE=false!", file=sys.stderr)
        print(f"   For better security, set SESSION_COOKIE_SECURE=true in Render environment variables.", file=sys.stderr)
    else:
        print(f"✅ Running in development mode (HTTP secure cookies disabled)", file=sys.stderr)

# File upload configuration
app.config['MAX_CONTENT_LENGTH'] = 50 * 1024 * 1024  # 50MB max

# ==================== Database Configuration ====================
def get_database_url():
    """Get database URL with proper error handling for local development"""
    
    # Check for Render's DATABASE_URL first (Production)
    database_url = os.environ.get('DATABASE_URL')
    
    if database_url:
        # Fix for Render's PostgreSQL URL format
        if database_url.startswith('postgres://'):
            database_url = database_url.replace('postgres://', 'postgresql://', 1)
        print(f"✅ Using production database from Render", file=sys.stderr)
        return database_url
    
    # Local development configurations
    print(f"🔄 No DATABASE_URL found, using local configuration", file=sys.stderr)
    
    # Check if user wants to use SQLite (easier for local testing)
    use_sqlite = os.environ.get('USE_SQLITE', 'False').lower() == 'true'
    
    if use_sqlite:
        sqlite_path = os.environ.get('SQLITE_PATH', 'house_rental.db')
        print(f"📁 Using SQLite database: {sqlite_path}", file=sys.stderr)
        return f'sqlite:///{sqlite_path}'
    
    # PostgreSQL local configuration
    postgres_user = os.environ.get('POSTGRES_USER', 'postgres')
    postgres_password = os.environ.get('POSTGRES_PASSWORD', '')
    postgres_host = os.environ.get('POSTGRES_HOST', 'localhost')
    postgres_port = os.environ.get('POSTGRES_PORT', '5432')
    postgres_db = os.environ.get('POSTGRES_DB', 'house_rental_db')
    
    # If no password is set, try without password first
    if not postgres_password:
        print(f"⚠️  No POSTGRES_PASSWORD set in .env file", file=sys.stderr)
        print(f"💡 To fix this, either:", file=sys.stderr)
        print(f"   1. Set USE_SQLITE=true in .env to use SQLite", file=sys.stderr)
        print(f"   2. Or add POSTGRES_PASSWORD=your_password to .env", file=sys.stderr)
        print(f"   3. Or install PostgreSQL and set up a database", file=sys.stderr)
        
        # Fall back to SQLite if PostgreSQL fails
        print(f"📁 Falling back to SQLite for local development", file=sys.stderr)
        return 'sqlite:///house_rental.db'
    
    return f'postgresql://{postgres_user}:{postgres_password}@{postgres_host}:{postgres_port}/{postgres_db}'

# Set the database URI
app.config['SQLALCHEMY_DATABASE_URI'] = get_database_url()
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

# Configure engine options based on database type
if app.config['SQLALCHEMY_DATABASE_URI'].startswith('sqlite'):
    # SQLite specific configuration
    app.config['SQLALCHEMY_ENGINE_OPTIONS'] = {
        'pool_size': 10,
        'pool_recycle': 300,
        'pool_pre_ping': True,
        'connect_args': {'check_same_thread': False}  # Required for SQLite with multiple threads
    }
else:
    # PostgreSQL configuration
    app.config['SQLALCHEMY_ENGINE_OPTIONS'] = {
        'pool_size': 10,
        'pool_recycle': 300,
        'pool_pre_ping': True,
    }

# ==================== Cloudinary Configuration ====================
def configure_cloudinary():
    """Configure Cloudinary with proper error handling"""
    cloud_name = os.environ.get('CLOUDINARY_CLOUD_NAME')
    api_key = os.environ.get('CLOUDINARY_API_KEY')
    api_secret = os.environ.get('CLOUDINARY_API_SECRET')
    
    if all([cloud_name, api_key, api_secret]):
        try:
            cloudinary.config(
                cloud_name=cloud_name,
                api_key=api_key,
                api_secret=api_secret,
                secure=True
            )
            # Test the configuration
            cloudinary.api.ping()
            print("✅ Cloudinary configured successfully", file=sys.stderr)
            return True
        except Exception as e:
            print(f"⚠️  Cloudinary configuration error: {e}", file=sys.stderr)
            print(f"💡 Cloudinary will be disabled. Image uploads will not work.", file=sys.stderr)
            return False
    else:
        print(f"⚠️  Cloudinary credentials not found in environment variables", file=sys.stderr)
        print(f"💡 To enable image uploads, add to .env:", file=sys.stderr)
        print(f"   CLOUDINARY_CLOUD_NAME=your_cloud_name", file=sys.stderr)
        print(f"   CLOUDINARY_API_KEY=your_api_key", file=sys.stderr)
        print(f"   CLOUDINARY_API_SECRET=your_api_secret", file=sys.stderr)
        return False

# Initialize Cloudinary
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
    
    def set_password(self, password):
        self.password_hash = hashlib.sha256(password.encode()).hexdigest()
    
    def check_password(self, password):
        return self.password_hash == hashlib.sha256(password.encode()).hexdigest()
    
    def to_dict(self):
        return {
            'id': self.id,
            'phone': self.phone,
            'name': self.name,
            'district': self.district,
            'town': self.town,
            'created_at': self.created_at.isoformat() if self.created_at else None
        }

class House(db.Model):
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
            'id': self.id,
            'house_name': self.house_name,
            'district': self.district,
            'town': self.town,
            'description': self.description,
            'rent_price': self.rent_price,
            'bedrooms': self.bedrooms,
            'bathrooms': self.bathrooms,
            'status': self.status,
            'latitude': self.latitude,
            'longitude': self.longitude,
            'image_urls': self.image_urls,
            'video_url': self.video_url,
            'landlord_name': self.landlord.name if self.landlord else None,
            'landlord_phone': self.landlord_phone
        }

# ==================== Helper Functions ====================

def login_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if 'landlord_phone' not in session:
            flash('Please login first', 'warning')
            return redirect(url_for('landlord_login'))
        return f(*args, **kwargs)
    return decorated_function

def upload_to_cloudinary(file, folder='house_images'):
    """Upload a file to Cloudinary and return the URL"""
    if not CLOUDINARY_CONFIGURED:
        flash('Cloudinary is not configured. Please contact administrator.', 'error')
        return None
    
    try:
        # Validate file size (max 10MB for images, 50MB for videos)
        file.seek(0, os.SEEK_END)
        file_size = file.tell()
        file.seek(0)
        
        if folder == 'house_videos' and file_size > 50 * 1024 * 1024:
            flash('Video file too large. Maximum size is 50MB.', 'error')
            return None
        elif folder == 'house_images' and file_size > 10 * 1024 * 1024:
            flash('Image file too large. Maximum size is 10MB.', 'error')
            return None
        
        upload_result = cloudinary.uploader.upload(
            file,
            folder=folder,
            resource_type='auto',
            allowed_formats=['jpg', 'jpeg', 'png', 'gif', 'mp4', 'mov', 'avi']
        )
        return upload_result['secure_url']
    except Exception as e:
        print(f"Cloudinary upload error: {e}", file=sys.stderr)
        flash(f'Upload failed: {str(e)}', 'error')
        return None

def delete_from_cloudinary(url):
    """Delete a file from Cloudinary by URL"""
    if not CLOUDINARY_CONFIGURED or not url:
        return False
    
    try:
        # Extract public_id from URL
        # URL format: https://res.cloudinary.com/cloud_name/folder/filename.jpg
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
    """Get Cloudinary configuration status"""
    return {
        'configured': CLOUDINARY_CONFIGURED,
        'cloud_name': os.environ.get('CLOUDINARY_CLOUD_NAME') if CLOUDINARY_CONFIGURED else None
    }

# ==================== Routes ====================

@app.route('/')
def index():
    houses = House.query.order_by(House.created_at.desc()).all()
    return render_template('index.html', houses=houses, cloudinary_status=get_cloudinary_status())

@app.route('/cloudinary-status')
def cloudinary_status():
    """Endpoint to check Cloudinary status"""
    return jsonify(get_cloudinary_status())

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
        
        existing = Landlord.query.filter_by(phone=phone).first()
        if existing:
            flash('Phone number already registered!', 'warning')
            return redirect(url_for('landlord_login'))
        
        landlord = Landlord(
            phone=phone,
            name=request.form.get('name'),
            district=request.form.get('district'),
            town=request.form.get('town')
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
        else:
            flash('Invalid phone number or password', 'error')
    
    return render_template('login.html')

@app.route('/dashboard')
@login_required
def dashboard():
    landlord = Landlord.query.filter_by(phone=session['landlord_phone']).first()
    if not landlord:
        session.clear()
        flash('Session expired. Please login again.', 'error')
        return redirect(url_for('landlord_login'))
    
    houses = House.query.filter_by(landlord_phone=session['landlord_phone']).order_by(House.created_at.desc()).all()
    return render_template('dashboard.html', landlord=landlord, houses=houses, cloudinary_status=get_cloudinary_status())

@app.route('/logout')
def logout():
    session.clear()
    flash('Logged out successfully', 'success')
    return redirect(url_for('index'))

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

@app.route('/house/add', methods=['GET', 'POST'])
@login_required
def add_house():
    if not CLOUDINARY_CONFIGURED:
        flash('⚠️ Cloudinary is not configured. Image upload will not work. Please contact administrator.', 'warning')
    
    if request.method == 'POST':
        image_urls = []
        upload_errors = []
        
        # Handle file uploads
        for i in range(1, 5):
            file = request.files.get(f'image{i}')
            if file and file.filename:
                url = upload_to_cloudinary(file, 'house_images')
                if url:
                    image_urls.append(url)
                else:
                    upload_errors.append(f'Image {i} upload failed')
        
        # Handle captured images from camera
        for i in range(1, 10):
            captured_img = request.form.get(f'captured_image_{i}')
            if captured_img:
                try:
                    img_data = re.sub('^data:image/.+;base64,', '', captured_img)
                    img_bytes = base64.b64decode(img_data)
                    file_obj = BytesIO(img_bytes)
                    url = upload_to_cloudinary(file_obj, 'house_images')
                    if url:
                        image_urls.append(url)
                    else:
                        upload_errors.append(f'Captured image {i} upload failed')
                except Exception as e:
                    print(f"Error processing captured image: {e}", file=sys.stderr)
                    upload_errors.append(f'Captured image {i} processing failed')
        
        if len(image_urls) < 4:
            flash(f'Please provide at least 4 images. Uploaded: {len(image_urls)} images', 'error')
            if upload_errors:
                flash(f'Errors: {", ".join(upload_errors[:3])}', 'error')
            return redirect(url_for('add_house'))
        
        # Handle video upload
        video_url = None
        video_file = request.files.get('video')
        if video_file and video_file.filename:
            video_url = upload_to_cloudinary(video_file, 'house_videos')
            if not video_url:
                flash('Video upload failed, but house was added without video.', 'warning')
        
        try:
            house = House(
                landlord_phone=session['landlord_phone'],
                house_name=request.form.get('house_name'),
                district=request.form.get('district'),
                town=request.form.get('town'),
                description=request.form.get('description'),
                rent_price=float(request.form.get('rent_price')),
                bedrooms=int(request.form.get('bedrooms')),
                bathrooms=int(request.form.get('bathrooms')),
                latitude=float(request.form.get('latitude')) if request.form.get('latitude') else None,
                longitude=float(request.form.get('longitude')) if request.form.get('longitude') else None,
                image_urls=image_urls,
                video_url=video_url
            )
            
            db.session.add(house)
            db.session.commit()
            
            flash(f'House added successfully with {len(image_urls)} images!', 'success')
            return redirect(url_for('dashboard'))
        except Exception as e:
            db.session.rollback()
            flash(f'Error saving house: {str(e)}', 'error')
            return redirect(url_for('add_house'))
    
    return render_template('add_house.html', cloudinary_status=get_cloudinary_status())

@app.route('/house/<int:house_id>')
def house_detail(house_id):
    house = House.query.get_or_404(house_id)
    landlord = Landlord.query.filter_by(phone=house.landlord_phone).first()
    return render_template('detail.html', house=house, landlord=landlord)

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
            
            # Handle new images (replace existing ones)
            new_images = []
            for i in range(1, 5):
                file = request.files.get(f'image{i}')
                if file and file.filename:
                    url = upload_to_cloudinary(file, 'house_images')
                    if url:
                        new_images.append(url)
            
            if new_images:
                # Delete old images from Cloudinary
                for old_url in house.image_urls:
                    delete_from_cloudinary(old_url)
                house.image_urls = new_images
            
            # Handle new video
            video_file = request.files.get('video')
            if video_file and video_file.filename:
                # Delete old video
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
        # Delete images from Cloudinary
        for image_url in house.image_urls:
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






#====routes for the home page links to other pages


# ── Quick-link routes ──────────────────────────────────────────────

@app.route('/houses-for-rent')
def houses_for_rent():
    """Show only properties listed for rent."""
    # If your House model has a listing_type or category field, filter here.
    # Fallback: show all houses for now.
    all_houses = House.query.all()
    # Example filter (adjust to your schema):
    # all_houses = House.query.filter_by(listing_type='rent').all()
    return render_template('index.html', houses=all_houses)


@app.route('/houses-for-sale')
def houses_for_sale():
    """Show only properties listed for sale."""
    all_houses = House.query.all()
    # all_houses = House.query.filter_by(listing_type='sale').all()
    return render_template('index.html', houses=all_houses)


@app.route('/land-for-sale')
def land_for_sale():
    """Show only land/plot listings for sale."""
    all_houses = House.query.all()
    # all_houses = House.query.filter_by(property_type='land').all()
    return render_template('index.html', houses=all_houses)


@app.route('/shops-for-rent')
def shops_for_rent():
    """Show rentals in Kisaasi."""
    all_houses = House.query.all()
    # all_houses = House.query.filter(
    #     House.town.ilike('kisaasi'),
    #     House.listing_type == 'rent'
    # ).all()
    return render_template('index.html', houses=all_houses)


@app.route('/function-spaces')
def function_spaces():
    """Show rentals in Ntinda."""
    all_houses = House.query.all()
    # all_houses = House.query.filter(
    #     House.town.ilike('ntinda'),
    #     House.listing_type == 'rent'
    # ).all()
    return render_template('index.html', houses=all_houses)


@app.route('/contact')
def contact_us():
    """Contact page."""
    return render_template('index.html')

@app.route("/diaspora")
def diaspora():
    return render_template("diaspora.html")





# ==================== Live Video Tour Request (WhatsApp) ====================

# Your WhatsApp number — change this to your real number (with country code, no +, no spaces)
TOUR_WHATSAPP_NUMBER = os.environ.get('TOUR_WHATSAPP_NUMBER', '256703446623')


@app.route('/request-video-tour', methods=['GET'])
def request_tour_form():
    """Show the live video tour request form."""
    return render_template('request_tour.html')


@app.route('/request-video-tour', methods=['POST'])
def request_video_tour():
    """Handle live video tour requests — redirect user to WhatsApp with pre-filled message."""
    whatsapp_phone = request.form.get('whatsapp_phone', '').strip()

    if not whatsapp_phone:
        flash('Please enter your WhatsApp phone number.', 'error')
        return redirect(url_for('request_tour_form'))

    # Validate the phone number
    clean_phone = re.sub(r'[\s\-]', '', whatsapp_phone)
    if not re.match(r'^\+?[0-9]{10,15}$', clean_phone):
        flash('Please enter a valid phone number (10-15 digits with country code).', 'error')
        return redirect(url_for('request_tour_form'))

    # Build the pre-filled WhatsApp message
    message = (
        f"Hello househuntug! I would like to request a LIVE VIDEO TOUR.\n\n"
        f"My WhatsApp number is: {whatsapp_phone}\n\n"
        f"Please contact me to arrange the tour. Thank you!"
    )

    # URL-encode the message so it works in a URL
    from urllib.parse import quote
    encoded_message = quote(message)

    # Redirect the user to WhatsApp (works on mobile app and WhatsApp Web on desktop)
    whatsapp_url = f"https://wa.me/{TOUR_WHATSAPP_NUMBER}?text={encoded_message}"
    return redirect(whatsapp_url)





#====this route enables SEO it is called a sitemap route

@app.route('/sitemap.xml')
def sitemap():
    pages = [
        'index',
        # Add your other public page endpoint names here
    ]

    xml = ['<?xml version="1.0" encoding="UTF-8"?>',
           '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']

    for page in pages:
        xml.append(
            f'<url><loc>{url_for(page, _external=True)}</loc></url>'
        )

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
        towns = db.session.query(House.town).distinct().all()
        return sorted([t[0] for t in towns if t[0]])
    
    def get_unique_districts():
        districts = db.session.query(House.district).distinct().all()
        return sorted([d[0] for d in districts if d[0]])
    
    def cloudinary_configured():
        return CLOUDINARY_CONFIGURED
    
    return dict(
        get_unique_towns=get_unique_towns, 
        get_unique_districts=get_unique_districts,
        cloudinary_configured=cloudinary_configured
    )

# ==================== Database Initialization ====================
def init_db():
    """Initialize database with error handling"""
    try:
        with app.app_context():
            db.create_all()
            print("✅ Database tables created successfully!", file=sys.stderr)
            
            # Print database info
            db_url = app.config['SQLALCHEMY_DATABASE_URI']
            if 'postgresql' in db_url:
                print(f"🐘 Connected to PostgreSQL database", file=sys.stderr)
            elif 'sqlite' in db_url:
                print(f"📁 Connected to SQLite database", file=sys.stderr)
            else:
                print(f"💾 Connected to database", file=sys.stderr)
                
    except Exception as e:
        print(f"❌ Database initialization error: {e}", file=sys.stderr)
        print(f"Please check your database configuration.", file=sys.stderr)
        
        if 'password authentication failed' in str(e):
            print(f"\n💡 To fix authentication error:", file=sys.stderr)
            print(f"   1. Create a .env file in your project root", file=sys.stderr)
            print(f"   2. Add your PostgreSQL password: POSTGRES_PASSWORD=your_password", file=sys.stderr)
            print(f"   3. Or use SQLite by adding: USE_SQLITE=true", file=sys.stderr)
        
        raise

# Initialize database when app starts
init_db()

# ==================== Run App ====================
if __name__ == '__main__':
    port = int(os.environ.get('PORT', 5000))
    debug_mode = os.environ.get('FLASK_DEBUG', 'False').lower() == 'true'
    app.run(host='0.0.0.0', port=port, debug=debug_mode)

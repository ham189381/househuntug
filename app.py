# app.py (Production Ready for Render Deployment)
import os
import base64
import re
import hashlib
from io import BytesIO
from datetime import datetime
from flask import Flask, render_template, request, redirect, url_for, flash, session, jsonify
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy import Integer, String, Float, Text, JSON, DateTime
from werkzeug.utils import secure_filename
from functools import wraps
import cloudinary
import cloudinary.uploader
import cloudinary.api
from dotenv import load_dotenv

# Load environment variables
load_dotenv()

# Initialize Flask app
app = Flask(__name__)

# ==================== Production Configuration ====================
# Secret key - use environment variable in production
app.config['SECRET_KEY'] = os.environ.get('SECRET_KEY', os.urandom(24).hex())

# Session configuration for production
app.config['SESSION_COOKIE_SECURE'] = os.environ.get('SESSION_COOKIE_SECURE', 'False').lower() == 'true'
app.config['SESSION_COOKIE_HTTPONLY'] = True
app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'
app.config['PERMANENT_SESSION_LIFETIME'] = 86400  # 24 hours

# File upload configuration
app.config['MAX_CONTENT_LENGTH'] = 50 * 1024 * 1024  # 50MB max

# ==================== Database Configuration ====================
# Get database URL from environment (Render provides this)
DATABASE_URL = os.environ.get('DATABASE_URL')

if DATABASE_URL:
    # Fix for Render's PostgreSQL URL format
    if DATABASE_URL.startswith('postgres://'):
        DATABASE_URL = DATABASE_URL.replace('postgres://', 'postgresql://', 1)
    app.config['SQLALCHEMY_DATABASE_URI'] = DATABASE_URL
else:
    # Local development fallback
    POSTGRES_USER = os.environ.get('POSTGRES_USER', 'postgres')
    POSTGRES_PASSWORD = os.environ.get('POSTGRES_PASSWORD', 'password')
    POSTGRES_HOST = os.environ.get('POSTGRES_HOST', 'localhost')
    POSTGRES_PORT = os.environ.get('POSTGRES_PORT', '5432')
    POSTGRES_DB = os.environ.get('POSTGRES_DB', 'house_rental_db')
    app.config['SQLALCHEMY_DATABASE_URI'] = f'postgresql://{POSTGRES_USER}:{POSTGRES_PASSWORD}@{POSTGRES_HOST}:{POSTGRES_PORT}/{POSTGRES_DB}'

app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
app.config['SQLALCHEMY_ENGINE_OPTIONS'] = {
    'pool_size': 10,
    'pool_recycle': 300,
    'pool_pre_ping': True,
}

# ==================== Cloudinary Configuration ====================
cloudinary.config(
    cloud_name=os.environ.get('CLOUDINARY_CLOUD_NAME'),
    api_key=os.environ.get('CLOUDINARY_API_KEY'),
    api_secret=os.environ.get('CLOUDINARY_API_SECRET'),
    secure=True
)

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
    try:
        upload_result = cloudinary.uploader.upload(
            file,
            folder=folder,
            resource_type='auto'
        )
        return upload_result['secure_url']
    except Exception as e:
        print(f"Cloudinary upload error: {e}")
        return None

def delete_from_cloudinary(url):
    """Delete a file from Cloudinary by URL"""
    try:
        if url:
            public_id = url.split('/')[-1].split('.')[0]
            cloudinary.uploader.destroy(public_id)
            return True
    except Exception as e:
        print(f"Cloudinary delete error: {e}")
        return False

# ==================== Routes ====================

@app.route('/')
def index():
    houses = House.query.order_by(House.created_at.desc()).all()
    return render_template('index.html', houses=houses)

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
    return render_template('dashboard.html', landlord=landlord, houses=houses)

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
    if request.method == 'POST':
        image_urls = []
        
        # Handle file uploads
        for i in range(1, 5):
            file = request.files.get(f'image{i}')
            if file and file.filename:
                url = upload_to_cloudinary(file, 'house_images')
                if url:
                    image_urls.append(url)
        
        # Handle captured images from camera
        for i in range(1, 10):
            captured_img = request.form.get(f'captured_image_{i}')
            if captured_img:
                img_data = re.sub('^data:image/.+;base64,', '', captured_img)
                img_bytes = base64.b64decode(img_data)
                file_obj = BytesIO(img_bytes)
                url = upload_to_cloudinary(file_obj, 'house_images')
                if url:
                    image_urls.append(url)
        
        if len(image_urls) < 4:
            flash('Please provide at least 4 images', 'error')
            return redirect(url_for('add_house'))
        
        # Handle video upload
        video_url = None
        video_file = request.files.get('video')
        if video_file and video_file.filename:
            video_url = upload_to_cloudinary(video_file, 'house_videos')
        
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
        
        flash('House added successfully!', 'success')
        return redirect(url_for('dashboard'))
    
    return render_template('add_house.html')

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
        
        # Handle new images
        new_images = []
        for i in range(1, 5):
            file = request.files.get(f'image{i}')
            if file and file.filename:
                url = upload_to_cloudinary(file, 'house_images')
                if url:
                    new_images.append(url)
        
        if new_images:
            house.image_urls = new_images
        
        # Handle new video
        video_file = request.files.get('video')
        if video_file and video_file.filename:
            video_url = upload_to_cloudinary(video_file, 'house_videos')
            if video_url:
                house.video_url = video_url
        
        db.session.commit()
        
        flash('House updated successfully!', 'success')
        return redirect(url_for('dashboard'))
    
    return render_template('edit_house.html', house=house)

@app.route('/house/delete/<int:house_id>')
@login_required
def delete_house(house_id):
    house = House.query.get_or_404(house_id)
    
    if house.landlord_phone != session['landlord_phone']:
        flash('Permission denied', 'error')
        return redirect(url_for('dashboard'))
    
    # Delete images from Cloudinary
    for image_url in house.image_urls:
        delete_from_cloudinary(image_url)
    
    if house.video_url:
        delete_from_cloudinary(house.video_url)
    
    db.session.delete(house)
    db.session.commit()
    
    flash('House deleted successfully', 'success')
    return redirect(url_for('dashboard'))

# ==================== Error Handlers ====================

@app.errorhandler(404)
def not_found_error(error):
    return render_template('404.html'), 404

@app.errorhandler(500)
def internal_error(error):
    db.session.rollback()
    return render_template('500.html'), 500

# ==================== Context Processors ====================

@app.context_processor
def utility_processor():
    def get_unique_towns():
        towns = db.session.query(House.town).distinct().all()
        return sorted([t[0] for t in towns if t[0]])
    
    def get_unique_districts():
        districts = db.session.query(House.district).distinct().all()
        return sorted([d[0] for d in districts if d[0]])
    
    return dict(get_unique_towns=get_unique_towns, get_unique_districts=get_unique_districts)

# ==================== Create Tables ====================
with app.app_context():
    db.create_all()
    print("✅ Database tables created successfully!")

# ==================== Run App ====================
if __name__ == '__main__':
    port = int(os.environ.get('PORT', 5000))
    debug_mode = os.environ.get('FLASK_DEBUG', 'False').lower() == 'true'
    app.run(host='0.0.0.0', port=port, debug=debug_mode)
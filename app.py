from flask import Flask, render_template, request, redirect, url_for, flash, jsonify
from flask_login import LoginManager, login_user, login_required, logout_user, current_user
from flask_bcrypt import Bcrypt
from models import db, User, Product, Category, Supplier, Invoice, InvoiceItem, Settings
from datetime import datetime

app = Flask(__name__)
app.config['SECRET_KEY'] = 'pharmacy-secret-key-123'
app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///pharmacy.db'
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

db.init_app(app)
bcrypt = Bcrypt(app)
login_manager = LoginManager(app)
login_manager.login_view = 'login'
login_manager.login_message_category = 'info'

@login_manager.user_loader
def load_user(user_id):
    return User.query.get(int(user_id))

# --- Routes ---

@app.route('/')
def home():
    if current_user.is_authenticated:
        return redirect(url_for('dashboard'))
    return redirect(url_for('login'))

@app.route('/login', methods=['GET', 'POST'])
def login():
    if current_user.is_authenticated:
        return redirect(url_for('dashboard'))
    
    if request.method == 'POST':
        username = request.form.get('username')
        password = request.form.get('password')
        user = User.query.filter_by(username=username).first()
        
        if user and bcrypt.check_password_hash(user.password, password):
            login_user(user)
            return redirect(url_for('dashboard'))
        else:
            flash('فشل تسجيل الدخول. يرجى التحقق من اسم المستخدم وكلمة المرور', 'danger')
            
    return render_template('login.html')

@app.route('/logout')
def logout():
    logout_user()
    return redirect(url_for('login'))

@app.route('/dashboard')
@login_required
def dashboard():
    products_count = Product.query.count()
    low_stock = Product.query.filter(Product.stock <= Product.min_stock).count()
    suppliers_count = Supplier.query.count()
    today_sales = Invoice.query.filter(db.func.date(Invoice.date) == datetime.today().date()).count()
    
    return render_template('dashboard.html', 
                         products_count=products_count, 
                         low_stock=low_stock,
                         suppliers_count=suppliers_count,
                         today_sales=today_sales)

# --- Product Management ---
@app.route('/products')
@login_required
def products():
    all_products = Product.query.all()
    categories = Category.query.all()
    suppliers = Supplier.query.all()
    return render_template('products.html', products=all_products, categories=categories, suppliers=suppliers)

@app.route('/product/add', methods=['POST'])
@login_required
def add_product():
    if request.method == 'POST':
        try:
            barcode = request.form.get('barcode')
            name = request.form.get('name')
            category_id = request.form.get('category_id')
            supplier_id = request.form.get('supplier_id')
            buy_price = float(request.form.get('buy_price'))
            sell_price = float(request.form.get('sell_price'))
            stock = int(request.form.get('stock'))
            min_stock = int(request.form.get('min_stock'))
            
            # Check if category exists, if not create generic one
            if not category_id:
                default_cat = Category.query.first()
                if not default_cat:
                    default_cat = Category(name="عام")
                    db.session.add(default_cat)
                    db.session.commit()
                category_id = default_cat.id

            new_product = Product(
                barcode=barcode,
                name=name,
                category_id=category_id,
                supplier_id=supplier_id if supplier_id else None,
                buy_price=buy_price,
                sell_price=sell_price,
                stock=stock,
                min_stock=min_stock
            )
            db.session.add(new_product)
            db.session.commit()
            flash('تم إضافة الدواء بنجاح', 'success')
        except Exception as e:
            flash(f'حدث خطأ: {str(e)}', 'danger')
            
    return redirect(url_for('products'))

@app.route('/product/delete/<int:id>')
@login_required
def delete_product(id):
    product = Product.query.get_or_404(id)
    db.session.delete(product)
    db.session.commit()
    flash('تم حذف الدواء', 'success')
    return redirect(url_for('products'))

# --- POS System ---
@app.route('/pos')
@login_required
def pos():
    return render_template('pos.html')

@app.route('/api/product/<barcode>')
@login_required
def get_product_by_barcode(barcode):
    product = Product.query.filter_by(barcode=barcode).first()
    if product:
        return jsonify({
            'success': True,
            'id': product.id,
            'name': product.name,
            'price': product.sell_price,
            'stock': product.stock
        })
    return jsonify({'success': False})

@app.route('/api/sale/complete', methods=['POST'])
@login_required
def complete_sale():
    data = request.json
    items = data.get('items', [])
    total = data.get('total', 0)
    
    if not items:
        return jsonify({'success': False, 'message': 'السلة فارغة'})
        
    try:
        # Create Invoice
        invoice = Invoice(
            user_id=current_user.id,
            total_amount=total
        )
        db.session.add(invoice)
        db.session.flush() # Get ID
        
        # Add Items and Update Stock
        for item in items:
            product = Product.query.get(item['id'])
            if product.stock < item['qty']:
                db.session.rollback()
                return jsonify({'success': False, 'message': f'الكمية غير متوفرة للصنف {product.name}'})
                
            product.stock -= item['qty']
            
            invoice_item = InvoiceItem(
                invoice_id=invoice.id,
                product_id=product.id,
                quantity=item['qty'],
                price=item['price']
            )
            db.session.add(invoice_item)
            
        db.session.commit()
        return jsonify({'success': True, 'invoice_id': invoice.id})
        
    except Exception as e:
        db.session.rollback()
        return jsonify({'success': False, 'message': str(e)})

# --- Suppliers & Categories Helper Routes ---
@app.route('/categories', methods=['POST'])
@login_required
def add_category():
    name = request.form.get('name')
    if name:
        cat = Category(name=name)
        db.session.add(cat)
        db.session.commit()
    return redirect(url_for('products'))

@app.route('/suppliers', methods=['GET', 'POST'])
@login_required
def suppliers():
    if request.method == 'POST':
        name = request.form.get('name')
        phone = request.form.get('phone')
        if name:
            sup = Supplier(name=name, phone=phone)
            db.session.add(sup)
            db.session.commit()
            flash('تم إضافة المورد بنجاح', 'success')
        
        # Check referrer to decide redirect
        if request.referrer and 'products' in request.referrer:
            return redirect(url_for('products'))
        return redirect(url_for('suppliers'))
    
    all_suppliers = Supplier.query.all()
    return render_template('suppliers.html', suppliers=all_suppliers)

@app.route('/supplier/delete/<int:id>')
@login_required
def delete_supplier(id):
    sup = Supplier.query.get_or_404(id)
    # Check if supplier has products? For now just delete or maybe prevent if linked.
    # We will just delete for simplicity as per request
    db.session.delete(sup)
    db.session.commit()
    flash('تم حذف المورد', 'success')
    return redirect(url_for('suppliers'))

@app.route('/reports')
@login_required
def reports():
    total_sales = db.session.query(db.func.sum(Invoice.total_amount)).scalar() or 0
    total_products = Product.query.count()
    low_stock_products = Product.query.filter(Product.stock <= Product.min_stock).all()
    recent_invoices = Invoice.query.order_by(Invoice.date.desc()).limit(10).all()
    
    return render_template('reports.html', 
                         total_sales=total_sales,
                         total_products=total_products,
                         low_stock_products=low_stock_products,
                         recent_invoices=recent_invoices)

@app.route('/settings', methods=['GET', 'POST'])
@login_required
def settings():
    settings_obj = Settings.query.first()
    if not settings_obj:
        settings_obj = Settings()
        db.session.add(settings_obj)
        db.session.commit()
        
    if request.method == 'POST':
        settings_obj.pharmacy_name = request.form.get('pharmacy_name')
        settings_obj.address = request.form.get('address')
        settings_obj.phone = request.form.get('phone')
        settings_obj.tax_rate = float(request.form.get('tax_rate', 0))
        settings_obj.currency = request.form.get('currency')
        settings_obj.invoice_footer = request.form.get('invoice_footer')
        db.session.commit()
        flash('تم حفظ الإعدادات بنجاح', 'success')
        
    return render_template('settings.html', settings=settings_obj)

if __name__ == '__main__':
    with app.app_context():
        db.create_all()
        # Create admin user if not exists
        if not User.query.filter_by(username='admin').first():
            hashed_pw = bcrypt.generate_password_hash('admin').decode('utf-8')
            admin = User(username='admin', password=hashed_pw, role='admin')
            db.session.add(admin)
            
            # Add some sample categories
            cats = ['أقراص', 'شراب', 'حقن', 'مستلزمات']
            for c in cats:
                db.session.add(Category(name=c))
                
            db.session.commit()
            print("Database initialized and Admin created (admin/admin)")
            
    app.run(debug=True, port=5000)

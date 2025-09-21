from flask import Flask, render_template, request, redirect, url_for, session, flash
import sqlite3, os, qrcode, re

app = Flask(__name__)
app.secret_key = "change_this_secret_in_prod"
DB = "canteen.db"

def init_db():
    need_seed = not os.path.exists(DB)
    conn = sqlite3.connect(DB)
    c = conn.cursor()
    c.execute("CREATE TABLE IF NOT EXISTS users (id INTEGER PRIMARY KEY AUTOINCREMENT, email TEXT UNIQUE, password TEXT, role TEXT, points INTEGER DEFAULT 0)")
    c.execute("CREATE TABLE IF NOT EXISTS menu (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT, price INTEGER, image TEXT, description TEXT)")
    c.execute("CREATE TABLE IF NOT EXISTS orders (id INTEGER PRIMARY KEY AUTOINCREMENT, customer TEXT, items TEXT, total INTEGER, status TEXT, paid INTEGER DEFAULT 0)")
    conn.commit()
    # seed data if empty
    c.execute("SELECT COUNT(*) FROM users")
    if c.fetchone()[0] == 0:
        c.execute("INSERT INTO users (email,password,role,points) VALUES (?,?,?,?)", ("admin@canteen.com","admin123","admin",0))
        c.execute("INSERT INTO users (email,password,role,points) VALUES (?,?,?,?)", ("user1@gmail.com","1234","customer",0))
    c.execute("SELECT COUNT(*) FROM menu")
    if c.fetchone()[0] == 0:
        items = [
            ("Burger",80,"burger.jpg","Classic cheeseburger with lettuce and sauce"),
            ("Pizza",150,"pizza.jpg","Cheesy pepperoni pizza slice"),
            ("Pasta",120,"pasta.jpg","Creamy alfredo pasta with herbs"),
            ("Sandwich",60,"sandwich.jpg","Grilled sandwich with veggies"),
            ("Fries",50,"fries.jpg","Crispy golden fries"),
            ("Cold Drink",40,"drink.jpg","Chilled soft drink")
        ]
        c.executemany("INSERT INTO menu (name,price,image,description) VALUES (?,?,?,?)", items)
    conn.commit(); conn.close()

init_db()

def get_db():
    return sqlite3.connect(DB)

# Home / menu
@app.route("/")
def index():
    conn = get_db(); c = conn.cursor()
    c.execute("SELECT * FROM menu ORDER BY id")
    menu = c.fetchall(); conn.close()
    return render_template("index.html", menu=menu)

# Register customer
@app.route("/register/customer", methods=["GET","POST"])
def register_customer():
    if request.method=="POST":
        email = request.form["email"].strip().lower()
        password = request.form["password"]
        if not re.match(r"[^@]+@[^@]+\.[^@]+", email):
            flash("Invalid email", "danger"); return redirect(url_for("register_customer"))
        conn = get_db(); c = conn.cursor()
        try:
            c.execute("INSERT INTO users (email,password,role,points) VALUES (?,?,?,?)", (email,password,"customer",0))
            conn.commit(); flash("Registered. Please login.", "success"); return redirect(url_for("login"))
        except sqlite3.IntegrityError:
            flash("Email already registered", "warning"); return redirect(url_for("register_customer"))
        finally:
            conn.close()
    return render_template("register_customer.html")

# Admin create admin (only admin logged in)
@app.route("/admin/add_admin", methods=["GET","POST"])
def add_admin():
    if "role" not in session or session.get("role")!="admin":
        flash("Admin access required", "danger"); return redirect(url_for("login"))
    if request.method=="POST":
        email = request.form["email"].strip().lower(); password = request.form["password"]
        conn = get_db(); c = conn.cursor()
        try:
            c.execute("INSERT INTO users (email,password,role,points) VALUES (?,?,?,?)", (email,password,"admin",0))
            conn.commit(); flash("New admin created", "success"); return redirect(url_for("admin_dashboard"))
        except sqlite3.IntegrityError:
            flash("Email already exists", "warning")
        finally:
            conn.close()
    return render_template("add_admin.html")

# Login
@app.route("/login", methods=["GET","POST"])
def login():
    if request.method=="POST":
        email = request.form["email"].strip().lower(); password = request.form["password"]
        conn = get_db(); c = conn.cursor()
        c.execute("SELECT * FROM users WHERE email=? AND password=?", (email,password))
        user = c.fetchone(); conn.close()
        if user:
            session["user"]=user[1]; session["role"]=user[3]; flash("Logged in","success")
            if user[3]=="admin": return redirect(url_for("admin_dashboard"))
            return redirect(url_for("customer_dashboard"))
        flash("Invalid credentials","danger")
    return render_template("login.html")

@app.route("/logout")
def logout():
    session.clear(); flash("Logged out","info"); return redirect(url_for("index"))

# Customer dashboard - orders & points
@app.route("/customer/dashboard")
def customer_dashboard():
    if "role" not in session or session.get("role")!="customer":
        flash("Customer login required","warning"); return redirect(url_for("login"))
    conn = get_db(); c = conn.cursor()
    c.execute("SELECT points FROM users WHERE email=?", (session["user"],))
    points = c.fetchone()[0]
    c.execute("SELECT * FROM orders WHERE customer=? ORDER BY id DESC", (session["user"],))
    orders = c.fetchall(); conn.close()
    return render_template("customer_dashboard.html", points=points, orders=orders)

# Payment / place order (quantity & redeem option)
@app.route("/payment/<int:menu_id>", methods=["GET","POST"])
def payment(menu_id):
    if "role" not in session or session.get("role")!="customer":
        flash("Please login as customer to order","warning"); return redirect(url_for("login"))
    conn = get_db(); c = conn.cursor()
    c.execute("SELECT * FROM menu WHERE id=?", (menu_id,)); item = c.fetchone()
    c.execute("SELECT points FROM users WHERE email=?", (session["user"],)); user_points = c.fetchone()[0]
    conn.close()
    if request.method=="POST":
        qty = int(request.form.get("quantity",1))
        use_points = request.form.get("use_points")=="yes"
        total_price = item[2] * qty
        conn = get_db(); c = conn.cursor()
        if use_points and user_points >= total_price:
            # redeem full
            c.execute("UPDATE users SET points = points - ? WHERE email=?", (total_price, session["user"]))
            c.execute("INSERT INTO orders (customer,items,total,status,paid) VALUES (?,?,?,?,1)",
                      (session["user"], f"{item[1]} x {qty}", 0, "Pending"))
        else:
            c.execute("INSERT INTO orders (customer,items,total,status) VALUES (?,?,?,?)",
                      (session["user"], f"{item[1]} x {qty}", total_price, "Pending"))
        order_id = c.lastrowid; conn.commit(); conn.close()
        # generate qr
        qr_dir = os.path.join("static","qr"); os.makedirs(qr_dir, exist_ok=True)
        qr_url = url_for('order_status', order_id=order_id, _external=True)
        qr_img = qrcode.make(qr_url); qr_path = os.path.join(qr_dir, f"order_{order_id}.png"); qr_img.save(qr_path)
        return render_template("order_success.html", order_id=order_id)
    return render_template("payment.html", item=item, user_points=user_points)

# Order status (public via QR or link)
@app.route("/order-status/<int:order_id>")
def order_status(order_id):
    conn = get_db(); c = conn.cursor(); c.execute("SELECT * FROM orders WHERE id=?", (order_id,))
    order = c.fetchone(); conn.close()
    if not order: return "Order not found", 404
    return render_template("order_status.html", order=order)

# Admin dashboard (orders, customers points)
@app.route("/admin/dashboard")
def admin_dashboard():
    if "role" not in session or session.get("role")!="admin":
        flash("Admin login required","danger"); return redirect(url_for("login"))
    conn = get_db(); c = conn.cursor()
    c.execute("SELECT * FROM orders ORDER BY id DESC"); orders = c.fetchall()
    c.execute("SELECT email,points FROM users WHERE role='customer'"); customers = c.fetchall()
    total_orders = len(orders); total_paid = sum(1 for o in orders if o[5]==1); total_revenue = sum(o[3] for o in orders if o[5]==1)
    conn.close()
    return render_template("admin_dashboard.html", orders=orders, customers=customers, total_orders=total_orders, total_paid=total_paid, total_revenue=total_revenue)

# Update status (admin)
@app.route("/update-status/<int:order_id>", methods=["POST"])
def update_status(order_id):
    if "role" not in session or session.get("role")!="admin":
        flash("Admin login required","danger"); return redirect(url_for("login"))
    new_status = request.form.get("status")
    conn = get_db(); c = conn.cursor(); c.execute("UPDATE orders SET status=? WHERE id=?", (new_status, order_id)); conn.commit(); conn.close()
    flash("Order status updated","success"); return redirect(url_for("admin_dashboard"))

# Mark paid & credit points (admin)
@app.route("/mark-paid/<int:order_id>")
def mark_paid(order_id):
    if "role" not in session or session.get("role")!="admin":
        flash("Admin login required","danger"); return redirect(url_for("login"))
    conn = get_db(); c = conn.cursor(); c.execute("SELECT customer,total FROM orders WHERE id=?", (order_id,)); ord = c.fetchone()
    if ord:
        customer, total = ord[0], ord[1]
        earned = (total // 100) * 10
        if earned>0:
            c.execute("UPDATE users SET points = points + ? WHERE email=?", (earned, customer))
    c.execute("UPDATE orders SET paid=1, status='Completed' WHERE id=?", (order_id,)); conn.commit(); conn.close()
    flash("Order marked paid and points credited","success"); return redirect(url_for("admin_dashboard"))

# Admin manage menu - list/add/edit/delete (image filename)
@app.route("/admin/menu", methods=["GET","POST"])
def admin_menu():
    if "role" not in session or session.get("role")!="admin":
        flash("Admin login required","danger"); return redirect(url_for("login"))
    conn = get_db(); c = conn.cursor()
    if request.method=="POST":
        name = request.form.get("name"); price = int(request.form.get("price")); image = request.form.get("image"); desc = request.form.get("desc")
        c.execute("INSERT INTO menu (name,price,image,description) VALUES (?,?,?,?)", (name,price,image,desc)); conn.commit()
    c.execute("SELECT * FROM menu ORDER BY id"); menu = c.fetchall(); conn.close()
    return render_template("admin_menu.html", menu=menu)

@app.route("/admin/menu/edit/<int:item_id>", methods=["GET","POST"])
def edit_menu(item_id):
    if "role" not in session or session.get("role")!="admin":
        flash("Admin login required","danger"); return redirect(url_for("login"))
    conn = get_db(); c = conn.cursor(); c.execute("SELECT * FROM menu WHERE id=?", (item_id,)); item = c.fetchone()
    if request.method=="POST":
        name = request.form.get("name"); price = int(request.form.get("price")); image = request.form.get("image"); desc = request.form.get("desc")
        c.execute("UPDATE menu SET name=?,price=?,image=?,description=? WHERE id=?", (name,price,image,desc,item_id)); conn.commit(); conn.close(); flash("Updated","success"); return redirect(url_for("admin_menu"))
    conn.close(); return render_template("edit_menu.html", item=item)

@app.route("/admin/menu/delete/<int:item_id>")
def delete_menu(item_id):
    if "role" not in session or session.get("role")!="admin":
        flash("Admin login required","danger"); return redirect(url_for("login"))
    conn = get_db(); c = conn.cursor(); c.execute("DELETE FROM menu WHERE id=?", (item_id,)); conn.commit(); conn.close(); flash("Deleted","info"); return redirect(url_for("admin_menu"))

if __name__ == "__main__":
    app.run(debug=True)

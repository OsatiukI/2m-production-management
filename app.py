
from flask import Flask, render_template, request, redirect, url_for
import sqlite3

app = Flask(__name__)

DATABASE = "database/production.db"


def get_db_connection():
    conn = sqlite3.connect(DATABASE)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = get_db_connection()

    # Таблица продуктов
    conn.execute("""
        CREATE TABLE IF NOT EXISTS products (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            packaging TEXT NOT NULL
        )
    """)

    # Добавляем стандартные продукты, если таблица пустая
    cursor = conn.execute("SELECT COUNT(*) FROM products")

    if cursor.fetchone()[0] == 0:
        conn.executemany(
            "INSERT INTO products (name, packaging) VALUES (?, ?)",
            [
                ("Sand", "Eimer – 8 Liter"),
                ("Sand", "Karton – 6 kg"),
                ("Diesel Pro", "Flasche – 500 ml"),
                ("Diesel Clean", "Flasche – 1 Liter")
            ]
        )

    # Таблица заказов
    conn.execute("""
        CREATE TABLE IF NOT EXISTS orders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            order_number TEXT NOT NULL,
            customer TEXT NOT NULL,
            product_id INTEGER NOT NULL,
            quantity REAL NOT NULL,
            deadline TEXT,
            instructions TEXT,
            status TEXT DEFAULT 'Offen',
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (product_id) REFERENCES products(id)
        )
    """)

    # Таблица партий (Chargennummer)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS order_batches (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            order_id INTEGER NOT NULL,
            batch_number TEXT NOT NULL,
            produced_quantity TEXT,
            FOREIGN KEY (order_id) REFERENCES orders(id)
        )
    """)

    conn.commit()
    conn.close()


@app.route("/")
def home():
    conn = get_db_connection()

    orders = conn.execute("""
        SELECT
            orders.*,
            products.name AS product_name,
            products.packaging AS packaging
        FROM orders
        JOIN products ON orders.product_id = products.id
        ORDER BY orders.id DESC
    """).fetchall()

    open_count = conn.execute(
        "SELECT COUNT(*) FROM orders WHERE status = 'Offen'"
    ).fetchone()[0]

    progress_count = conn.execute(
        "SELECT COUNT(*) FROM orders WHERE status = 'In Bearbeitung'"
    ).fetchone()[0]

    completed_count = conn.execute(
        "SELECT COUNT(*) FROM orders WHERE status = 'Abgeschlossen'"
    ).fetchone()[0]

    conn.close()

    return render_template(
        "index.html",
        orders=orders,
        open_count=open_count,
        progress_count=progress_count,
        completed_count=completed_count
    )


@app.route("/order/<int:order_id>")
def order_details(order_id):
    conn = get_db_connection()

    order = conn.execute("""
        SELECT
            orders.*,
            products.name AS product_name,
            products.packaging AS packaging
        FROM orders
        JOIN products ON orders.product_id = products.id
        WHERE orders.id = ?
    """, (order_id,)).fetchone()

    batches = conn.execute("""
            SELECT *
            FROM order_batches
            WHERE order_id = ?
            ORDER BY id ASC
        """, (order_id,)).fetchall()

    conn.close()

    if order is None:
        return "Auftrag nicht gefunden", 404

    return render_template(
        "order_details.html",
        order=order,
        batches=batches
    )


@app.route("/create-order", methods=["GET", "POST"])
def create_order():
    conn = get_db_connection()

    if request.method == "POST":
        conn.execute("""
            INSERT INTO orders (
                order_number,
                customer,
                product_id,
                quantity,
                deadline,
                instructions
            )
            VALUES (?, ?, ?, ?, ?, ?)
        """, (
            request.form["order_number"],
            request.form["customer"],
            request.form["product_id"],
            request.form["quantity"],
            request.form["deadline"],
            request.form["instructions"]
        ))

        conn.commit()
        conn.close()

        return redirect(url_for("home"))

    products = conn.execute(
        "SELECT * FROM products"
    ).fetchall()

    conn.close()

    return render_template(
        "create_order.html",
        products=products
    )

@app.route("/order/<int:order_id>/add-batch", methods=["POST"])
def add_batch(order_id):
    batch_number = request.form["batch_number"].strip()
    produced_quantity = request.form.get("produced_quantity", "").strip()

    if not batch_number:
        return redirect(url_for("order_details", order_id=order_id))

    conn = get_db_connection()

    conn.execute("""
        INSERT INTO order_batches (
            order_id,
            batch_number,
            produced_quantity
        )
        VALUES (?, ?, ?)
    """, (
        order_id,
        batch_number,
        produced_quantity or None
    ))

    conn.commit()
    conn.close()

    return redirect(url_for("order_details", order_id=order_id))


if __name__ == "__main__":
    init_db()
    app.run(debug=True)




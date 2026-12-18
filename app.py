from flask import Flask, render_template_string

app = Flask(__name__)

HTML_TEMPLATE = """
<!DOCTYPE html>
<html lang="uk">
<head>
    <meta charset="UTF-8">
    <title>Мій перший сайт</title>
    <style>
        body { font-family: Arial, sans-serif; margin: 40px; background-color: #f4f4f9; }
        .container { max-width: 600px; margin: auto; background: white; padding: 20px; border-radius: 8px; }
        a { color: #0066cc; text-decoration: none; margin-right: 15px; }
    </style>
</head>
<body>
    <div class="container">
        <nav>
            <a href="/">Головна</a>
            <a href="/about">Про сайт</a>
        </nav>
        <h1>{{ title }}</h1>
        <p>{{ text }}</p>
    </div>
</body>
</html>
"""

@app.route("/")
def home():
    return render_template_string(
        HTML_TEMPLATE,
        title="Вітаю на головній сторінці!",
        text="Цей сайт працює на Python та Flask."
    )

@app.route("/about")
def about():
    return render_template_string(
        HTML_TEMPLATE,
        title="Про проєкт",
        text="Це друга сторінка, створена через окремий маршрут (route)."
    )

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=True)

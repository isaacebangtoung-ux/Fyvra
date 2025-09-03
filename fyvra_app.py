# --- Vérification rapide des dépendances (ajoute ceci tout en haut du fichier) ---
import importlib, sys

_required = [
    "flask",
    "flask_sqlalchemy",
    "flask_login",
    "flask_wtf",
    "wtforms",
    "email_validator",
    "werkzeug",
]

_missing = []
for m in _required:
    try:
        importlib.import_module(m)
    except Exception:
        _missing.append(m)

if _missing:
    print("Modules Python manquants :", _missing)
    print("Active ton virtualenv et installe-les avec (copie/colle) :")
    print("  python -m pip install " + " ".join(_missing))
    # On quitte proprement pour éviter des erreurs bizarres dans l'éditeur/terminal
    sys.exit(1)
# --- Fin vérif ---

import os
import json
from datetime import datetime
from typing import List

from flask import Flask, request, redirect, url_for, flash, abort, render_template_string
from flask_sqlalchemy import SQLAlchemy
from flask_login import LoginManager, UserMixin, login_user, login_required, logout_user, current_user
from flask_wtf import FlaskForm
from wtforms import StringField, PasswordField, SubmitField, TextAreaField
from wtforms.validators import DataRequired, Length, EqualTo, ValidationError
from wtforms.fields.simple import HiddenField
from email_validator import validate_email, EmailNotValidError
from werkzeug.security import generate_password_hash, check_password_hash

# Configuration de l’app
BASE_DIR = os.path.abspath(os.path.dirname(__file__))
DB_PATH = os.path.join(BASE_DIR, "fyvra.db")

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("FYVRA_SECRET_KEY", "dev-change-me-please")
app.config["SQLALCHEMY_DATABASE_URI"] = f"sqlite:///{DB_PATH}"
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False

db = SQLAlchemy(app)
login_manager = LoginManager(app)
login_manager.login_view = "login"

# ---------------------------
# Modèles
# ---------------------------

class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    email = db.Column(db.String(120), unique=True, nullable=False)
    password_hash = db.Column(db.String(128), nullable=False)
    polls = db.relationship("Poll", backref="author", lazy=True)

    def set_password(self, password: str):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password: str) -> bool:
        return check_password_hash(self.password_hash, password)


class Poll(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    question = db.Column(db.String(200), nullable=False)
    options_json = db.Column(db.Text, nullable=False)  # Stocke les options comme JSON
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    votes = db.relationship("Vote", backref="poll", lazy=True)

    @property
    def options(self) -> List[str]:
        return json.loads(self.options_json)

    def results(self):
        counts = {opt: 0 for opt in self.options}
        for v in self.votes:
            counts[v.choice] += 1
        return counts


class Vote(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    choice = db.Column(db.String(200), nullable=False)
    poll_id = db.Column(db.Integer, db.ForeignKey("poll.id"), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)


@login_manager.user_loader
def load_user(user_id):
    return User.query.get(int(user_id))

# ---------------------------
# Formulaires
# ---------------------------

class RegisterForm(FlaskForm):
    username = StringField("Nom d'utilisateur", validators=[DataRequired(), Length(min=3, max=80)])
    email = StringField("Email", validators=[DataRequired()])
    password = PasswordField("Mot de passe", validators=[DataRequired(), Length(min=6)])
    confirm = PasswordField("Confirmer", validators=[DataRequired(), EqualTo("password")])
    submit = SubmitField("S'inscrire")

    def validate_email(self, email_field):
        try:
            validate_email(email_field.data)
        except EmailNotValidError:
            raise ValidationError("Email invalide.")


class LoginForm(FlaskForm):
    username = StringField("Nom d'utilisateur", validators=[DataRequired()])
    password = PasswordField("Mot de passe", validators=[DataRequired()])
    submit = SubmitField("Connexion")


class PollForm(FlaskForm):
    question = StringField("Question", validators=[DataRequired(), Length(min=5, max=200)])
    options = TextAreaField("Options (une par ligne)", validators=[DataRequired()])
    submit = SubmitField("Créer le sondage")


# ---------------------------
# Routes
# ---------------------------

@app.route("/")
def index():
    polls = Poll.query.order_by(Poll.created_at.desc()).all()
    return render_template_string(TEMPLATE_INDEX, polls=polls)


@app.route("/register", methods=["GET", "POST"])
def register():
    form = RegisterForm()
    if form.validate_on_submit():
        if User.query.filter_by(username=form.username.data).first():
            flash("Nom déjà pris.")
            return redirect(url_for("register"))
        user = User(username=form.username.data, email=form.email.data)
        user.set_password(form.password.data)
        db.session.add(user)
        db.session.commit()
        flash("Compte créé avec succès !")
        return redirect(url_for("login"))
    return render_template_string(TEMPLATE_REGISTER, form=form)


@app.route("/login", methods=["GET", "POST"])
def login():
    form = LoginForm()
    if form.validate_on_submit():
        user = User.query.filter_by(username=form.username.data).first()
        if user and user.check_password(form.password.data):
            login_user(user)
            return redirect(url_for("index"))
        flash("Identifiants invalides.")
    return render_template_string(TEMPLATE_LOGIN, form=form)


@app.route("/logout")
@login_required
def logout():
    logout_user()
    return redirect(url_for("index"))


@app.route("/create", methods=["GET", "POST"])
@login_required
def create():
    form = PollForm()
    if form.validate_on_submit():
        options = [opt.strip() for opt in form.options.data.splitlines() if opt.strip()]
        if len(options) < 2:
            flash("Il faut au moins 2 options.")
            return redirect(url_for("create"))
        poll = Poll(question=form.question.data, options_json=json.dumps(options), author=current_user)
        db.session.add(poll)
        db.session.commit()
        return redirect(url_for("index"))
    return render_template_string(TEMPLATE_CREATE, form=form)


@app.route("/poll/<int:poll_id>", methods=["GET", "POST"])
@login_required
def poll_detail(poll_id):
    poll = Poll.query.get_or_404(poll_id)
    if request.method == "POST":
        choice = request.form.get("choice")
        if choice not in poll.options:
            flash("Choix invalide.")
        else:
            existing = Vote.query.filter_by(user_id=current_user.id, poll_id=poll.id).first()
            if existing:
                flash("Tu as déjà voté.")
            else:
                vote = Vote(choice=choice, poll=poll, user_id=current_user.id)
                db.session.add(vote)
                db.session.commit()
                flash("Vote enregistré !")
        return redirect(url_for("poll_detail", poll_id=poll.id))
    return render_template_string(TEMPLATE_POLL, poll=poll)


# ---------------------------
# Templates intégrés
# ---------------------------

TEMPLATE_INDEX = """
<!doctype html>
<title>Fyvra</title>
<h1>Bienvenue sur Fyvra 🚀</h1>
{% if current_user.is_authenticated %}
<p>Connecté en tant que {{ current_user.username }} | <a href="{{ url_for('logout') }}">Déconnexion</a></p>
<p><a href="{{ url_for('create') }}">Créer un sondage</a></p>
{% else %}
<p><a href="{{ url_for('login') }}">Connexion</a> | <a href="{{ url_for('register') }}">Inscription</a></p>
{% endif %}
<hr>
{% for poll in polls %}
<div>
    <h3><a href="{{ url_for('poll_detail', poll_id=poll.id) }}">{{ poll.question }}</a></h3>
    <p>Par {{ poll.author.username }} le {{ poll.created_at.strftime("%d/%m/%Y %H:%M") }}</p>
</div>
<hr>
{% else %}
<p>Aucun sondage encore. Crée le premier !</p>
{% endfor %}
"""

TEMPLATE_REGISTER = """
<!doctype html>
<title>Inscription</title>
<h1>Créer un compte</h1>
<form method="post">
    {{ form.hidden_tag() }}
    {{ form.username.label }} {{ form.username() }}<br>
    {{ form.email.label }} {{ form.email() }}<br>
    {{ form.password.label }} {{ form.password() }}<br>
    {{ form.confirm.label }} {{ form.confirm() }}<br>
    {{ form.submit() }}
</form>
"""

TEMPLATE_LOGIN = """
<!doctype html>
<title>Connexion</title>
<h1>Se connecter</h1>
<form method="post">
    {{ form.hidden_tag() }}
    {{ form.username.label }} {{ form.username() }}<br>
    {{ form.password.label }} {{ form.password() }}<br>
    {{ form.submit() }}
</form>
"""

TEMPLATE_CREATE = """
<!doctype html>
<title>Créer un sondage</title>
<h1>Nouveau sondage</h1>
<form method="post">
    {{ form.hidden_tag() }}
    {{ form.question.label }} {{ form.question() }}<br>
    {{ form.options.label }} {{ form.options(rows=5, cols=40) }}<br>
    {{ form.submit() }}
</form>
"""

TEMPLATE_POLL = """
<!doctype html>
<title>{{ poll.question }}</title>
<h1>{{ poll.question }}</h1>
<form method="post">
    {% for opt in poll.options %}
        <input type="radio" name="choice" value="{{ opt }}"> {{ opt }}<br>
    {% endfor %}
    <button type="submit">Voter</button>
</form>
<h2>Résultats :</h2>
<ul>
{% for opt, count in poll.results().items() %}
    <li>{{ opt }} : {{ count }} votes</li>
{% endfor %}
</ul>
<a href="{{ url_for('index') }}">Retour</a>
"""

# ---------------------------
# Main
# ---------------------------

if __name__ == "__main__":
    with app.app_context():
        db.create_all()
    app.run(debug=True)
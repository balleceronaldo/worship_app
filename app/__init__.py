from datetime import datetime

from flask import Flask

from .auth import get_current_user
from .extensions import db, migrate
from .routes.api import api_bp
from .routes.web import web_bp


def create_app() -> Flask:
    app = Flask(__name__)
    app.config.from_object("app.config.Config")

    db.init_app(app)
    migrate.init_app(app, db)

    app.register_blueprint(api_bp, url_prefix="/api")
    app.register_blueprint(web_bp)

    @app.context_processor
    def inject_globals() -> dict:
        return {
            "current_year": datetime.utcnow().year,
            "current_user": get_current_user(),
        }

    if app.config.get("AUTO_CREATE_DB", False):
        with app.app_context():
            db.create_all()

    return app

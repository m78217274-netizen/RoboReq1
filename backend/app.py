"""RoboReq Flask REST API Application Entrypoint."""

import logging
import re
from pathlib import Path
from flask import Flask, jsonify, send_from_directory
from flask_cors import CORS
from werkzeug.exceptions import HTTPException

from config import Config
from database import init_db
from routes.agent_routes import agent_bp
from routes.auth_routes import auth_bp
from routes.requisition_routes import requisition_bp
from routes.workspace_routes import workspace_bp

FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"


def create_app(database_url: str | None = None, seed_demo: bool | None = None) -> Flask:
    """Application factory creating and configuring the Flask REST API."""
    app = Flask(__name__)
    app.config["SECRET_KEY"] = Config.SECRET_KEY

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    cors_origins = list(Config.CORS_ORIGINS)
    if Config.ENV == "development":
        cors_origins.extend([
            "null",
            re.compile(r"^https?://(localhost|127\.0\.0\.1)(:\d+)?$"),
        ])

    CORS(
        app,
        resources={r"/api/*": {"origins": cors_origins}},
        supports_credentials=True,
        allow_headers=["Content-Type", "Authorization"],
        methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    )

    init_db(database_url=database_url, seed_demo=seed_demo)

    app.register_blueprint(auth_bp)
    app.register_blueprint(workspace_bp)
    app.register_blueprint(requisition_bp)
    app.register_blueprint(agent_bp)

    @app.get("/")
    def root():
        if FRONTEND_DIR.exists() and (FRONTEND_DIR / "index.html").exists():
            return send_from_directory(FRONTEND_DIR, "index.html")
        return jsonify({
            "service": "RoboReq Procurement & Requisition REST API",
            "health": "/api/health",
        }), 200

    @app.get("/<path:filename>")
    def frontend_assets(filename: str):
        if filename.startswith("api/"):
            return jsonify({"error": "Endpoint not found", "code": 404}), 404
        target = FRONTEND_DIR / filename
        if target.is_file():
            return send_from_directory(FRONTEND_DIR, filename)
        if FRONTEND_DIR.exists() and (FRONTEND_DIR / "index.html").exists():
            return send_from_directory(FRONTEND_DIR, "index.html")
        return jsonify({"error": "Not found", "code": 404}), 404

    @app.errorhandler(HTTPException)
    def handle_http_exception(err: HTTPException):
        return jsonify({"error": err.description, "code": err.code}), err.code

    @app.errorhandler(Exception)
    def handle_unexpected_error(err: Exception):
        app.logger.exception("Unhandled server error: %s", err)
        return jsonify({"error": "Internal server error", "code": "INTERNAL_ERROR"}), 500

    return app


app = create_app()

if __name__ == "__main__":
    import os

    port = int(os.getenv("PORT", "5000"))
    app.run(host="0.0.0.0", port=port, debug=Config.DEBUG)

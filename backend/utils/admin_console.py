"""知识库审核台静态资源。

静态页随后端镜像发布（仓库 backend/console -> 容器 /app/console），
由 Flask 在 /rag/ 下提供。backend.pinf.top 已整站反代到后端，
因此无需为审核台单独改动 openresty 配置。
"""
import os

from flask import redirect, send_from_directory

CONSOLE_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "console"
)

URL_PREFIX = "/rag"


def console_asset(filename):
    """返回审核台静态文件；不存在或越界由 send_from_directory 处理为 404。"""
    response = send_from_directory(CONSOLE_DIR, filename)
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    return response


def register_console_routes(app):
    """挂载审核台路由：/rag 跳转、/rag/ 首页、/rag/<path> 静态资源。"""

    @app.route(URL_PREFIX)
    def rag_console_redirect():
        return redirect(URL_PREFIX + "/", code=308)

    @app.route(URL_PREFIX + "/")
    def rag_console_index():
        return console_asset("index.html")

    @app.route(URL_PREFIX + "/<path:filename>")
    def rag_console_file(filename):
        return console_asset(filename)

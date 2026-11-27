"""服务启动入口：python run.py。配置见 config.py 环境变量。"""
import uvicorn

from app.config import settings

if __name__ == "__main__":
    uvicorn.run("app.main:app", host=settings.host, port=settings.port,
                log_level=settings.log_level.lower(), access_log=False)

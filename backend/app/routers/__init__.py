"""业务路由汇总：所有模块共用一套资源路由，由领域服务完成分派。"""
from __future__ import annotations

# packaging 含 /api/equipment-packaging/{resource}/{id} 等多段路径，
# 必须在通用资源路由之前注册，否则会被 /api/{module}/{entry_id} 抢先匹配。
from app.routers import dashboard, packaging, resource

ROUTERS = [dashboard, packaging, resource]

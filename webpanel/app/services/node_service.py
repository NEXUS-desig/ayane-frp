"""
节点服务 - 处理节点相关的业务逻辑
"""
from .node_validators import _valid_host  # noqa: F401
from .node_registry import RegistryMixin
from .node_presence import PresenceMixin
from .node_traffic import TrafficMixin


class NodeService(RegistryMixin, PresenceMixin, TrafficMixin):
    """节点服务门面：注册/在线/流量三组能力由 mixin 组合。"""

    
    
    
    
    






    


    
node_service = NodeService()

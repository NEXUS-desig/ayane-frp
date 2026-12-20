use serde_json::Value;
use std::collections::BTreeMap;

#[derive(Clone, Default)]
pub struct Tunnel {
    pub id: String,
    pub name: String,
    pub ttype: String,
    pub local_ip: String,
    pub local_port: u64,
    pub remote_port: Option<u64>,
    pub node_host: String,
    pub node_port: u64,
    pub status: String,
}

impl Tunnel {
    pub fn from_json(value: &Value) -> Self {
        let number = |key: &str| value.get(key).and_then(Value::as_u64).unwrap_or(0);
        Tunnel {
            id: value
                .get("tunnel_id")
                .or_else(|| value.get("id"))
                .and_then(Value::as_str)
                .unwrap_or_default()
                .to_string(),
            name: value
                .get("name")
                .and_then(Value::as_str)
                .unwrap_or("未命名")
                .to_string(),
            ttype: value
                .get("type")
                .and_then(Value::as_str)
                .unwrap_or("tcp")
                .to_string(),
            local_ip: value
                .get("local_ip")
                .and_then(Value::as_str)
                .unwrap_or("127.0.0.1")
                .to_string(),
            local_port: number("local_port"),
            remote_port: value.get("remote_port").and_then(Value::as_u64),
            node_host: value
                .get("node_host")
                .and_then(Value::as_str)
                .unwrap_or_default()
                .to_string(),
            node_port: value
                .get("node_port")
                .and_then(Value::as_u64)
                .unwrap_or(7000),
            status: value
                .get("status")
                .and_then(Value::as_str)
                .unwrap_or("stopped")
                .to_string(),
        }
    }

    pub fn online(&self) -> bool {
        matches!(self.status.as_str(), "online" | "running")
    }
}

#[derive(Clone, Copy, PartialEq)]
pub enum Page {
    Tunnels,
    Nodes,
}

#[derive(Clone, Default)]
pub struct NodeFull {
    pub name: String,
    pub host: String,
    pub port: u64,
    pub status: String,
    pub approved: i64,
    pub cpu: f64,
    pub mem: f64,
    pub clients: i64,
}

#[derive(Clone, Default)]
pub struct NodeInfo {
    pub id: String,
    pub name: String,
    pub host: String,
    pub port: u64,
}

pub struct Data {
    pub tunnels: Vec<Tunnel>,
    pub user: Value,
    pub nodes: Value,
    pub levels: BTreeMap<i64, String>,
    pub checkin: Value,
    pub node_list: Vec<NodeInfo>,
    pub all_nodes: Vec<NodeFull>,
    pub server: Value,
}

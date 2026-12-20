use crate::models::{Data, NodeFull, NodeInfo, Tunnel};
use serde_json::Value;
use std::collections::BTreeMap;
use std::time::Duration;

const LAUNCHER_SIGN_KEY: &str = "chuanyun-launcher-v1";
const LAUNCHER_WINDOW: u64 = 300;

#[derive(Clone)]
pub struct Panel {
    pub base: String,
    client: reqwest::blocking::Client,
}

fn launcher_ticket() -> String {
    let key: u64 = LAUNCHER_SIGN_KEY.bytes().map(|byte| byte as u64).sum();
    let bucket = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map(|duration| duration.as_secs())
        .unwrap_or(0)
        / LAUNCHER_WINDOW;
    format!("{bucket}:{}", bucket ^ key)
}

impl Panel {
    pub fn login(base: &str, user: &str, password: &str) -> Result<Panel, String> {
        let mut headers = reqwest::header::HeaderMap::new();
        headers.insert(
            "X-CloudFRP-Client",
            reqwest::header::HeaderValue::from_static("launcher"),
        );
        if let Ok(value) = reqwest::header::HeaderValue::from_str(&launcher_ticket()) {
            headers.insert("X-CloudFRP-Ticket", value);
        }
        let client = reqwest::blocking::Client::builder()
            .cookie_store(true)
            .default_headers(headers)
            .redirect(reqwest::redirect::Policy::none())
            .timeout(Duration::from_secs(15))
            .build()
            .map_err(|error| error.to_string())?;
        let base = base.trim_end_matches('/').to_string();
        let response = client
            .post(format!("{base}/login"))
            .form(&[
                ("username", user),
                ("password", password),
                ("captcha", "verified"),
                ("remember", "on"),
            ])
            .send()
            .map_err(|error| format!("无法连接面板：{error}"))?;
        let status = response.status().as_u16();
        if status >= 400 {
            return Err(format!("登录失败（HTTP {status}）"));
        }
        let panel = Panel { base, client };
        let info = panel.get("/api/user-info")?;
        if info
            .get("username")
            .and_then(Value::as_str)
            .unwrap_or_default()
            .is_empty()
        {
            return Err("用户名或密码错误".into());
        }
        Ok(panel)
    }

    pub fn get(&self, path: &str) -> Result<Value, String> {
        let response = self
            .client
            .get(format!("{}{}", self.base, path))
            .send()
            .map_err(|error| error.to_string())?;
        if !response.status().is_success() {
            return Err(format!("HTTP {}", response.status().as_u16()));
        }
        response.json::<Value>().map_err(|error| error.to_string())
    }

    pub fn post(&self, path: &str, body: &Value) -> Result<Value, String> {
        let response = self
            .client
            .post(format!("{}{}", self.base, path))
            .json(body)
            .send()
            .map_err(|error| error.to_string())?;
        let status = response.status();
        let value: Value = response.json().unwrap_or_else(|_| serde_json::json!({}));
        if status.is_success() {
            if value.get("success").and_then(Value::as_bool) == Some(false) {
                return Err(value
                    .get("message")
                    .or_else(|| value.get("error"))
                    .and_then(Value::as_str)
                    .unwrap_or("请求失败")
                    .to_string());
            }
            Ok(value)
        } else {
            Err(value
                .get("error")
                .or_else(|| value.get("message"))
                .and_then(Value::as_str)
                .unwrap_or("请求失败")
                .to_string())
        }
    }

    pub fn delete(&self, path: &str) -> Result<(), String> {
        let response = self
            .client
            .delete(format!("{}{}", self.base, path))
            .send()
            .map_err(|error| error.to_string())?;
        if response.status().is_success() {
            Ok(())
        } else {
            let value: Value = response.json().unwrap_or_else(|_| serde_json::json!({}));
            Err(value
                .get("error")
                .and_then(Value::as_str)
                .unwrap_or("删除失败")
                .to_string())
        }
    }

    pub fn fetch(&self) -> Result<Data, String> {
        let tunnels_json = self.get("/api/tunnels")?;
        let user = self.get("/api/user-info")?;
        let nodes = self.get("/api/nodes/stats")?;
        let levels_json = self.get("/api/membership/levels")?;
        let checkin = self.get("/api/checkin/stats")?;
        let nodes_json = self.get("/api/nodes")?;
        let server = self.get("/api/server/status")?;

        let tunnels = tunnels_json
            .get("tunnels")
            .and_then(Value::as_array)
            .map(|items| items.iter().map(Tunnel::from_json).collect())
            .unwrap_or_default();

        let mut levels = BTreeMap::new();
        if let Some(items) = levels_json.get("levels").and_then(Value::as_array) {
            for item in items {
                let id = item.get("id").and_then(Value::as_i64).unwrap_or(0);
                let name = item.get("level_name").and_then(Value::as_str).unwrap_or("");
                levels.insert(id, name.to_string());
            }
        }

        let mut node_list = Vec::new();
        let mut all_nodes = Vec::new();
        if let Some(items) = nodes_json.get("nodes").and_then(Value::as_array) {
            for item in items {
                let approved = item.get("approved").and_then(Value::as_i64).unwrap_or(0);
                let stats = item
                    .get("stats")
                    .cloned()
                    .unwrap_or_else(|| serde_json::json!({}));
                all_nodes.push(NodeFull {
                    name: item
                        .get("name")
                        .and_then(Value::as_str)
                        .unwrap_or("节点")
                        .to_string(),
                    host: item
                        .get("host")
                        .and_then(Value::as_str)
                        .unwrap_or_default()
                        .to_string(),
                    port: item.get("port").and_then(Value::as_u64).unwrap_or(7000),
                    status: item
                        .get("status")
                        .and_then(Value::as_str)
                        .unwrap_or("offline")
                        .to_string(),
                    approved,
                    cpu: stats
                        .get("cpu_usage")
                        .and_then(Value::as_f64)
                        .unwrap_or(0.0),
                    mem: stats
                        .get("memory_usage")
                        .and_then(Value::as_f64)
                        .unwrap_or(0.0),
                    clients: stats
                        .get("client_count")
                        .and_then(Value::as_i64)
                        .unwrap_or(0),
                });
                if approved == 1 {
                    node_list.push(NodeInfo {
                        id: item
                            .get("node_id")
                            .and_then(Value::as_str)
                            .unwrap_or_default()
                            .to_string(),
                        name: item
                            .get("name")
                            .and_then(Value::as_str)
                            .unwrap_or("节点")
                            .to_string(),
                        host: item
                            .get("host")
                            .and_then(Value::as_str)
                            .unwrap_or_default()
                            .to_string(),
                        port: item.get("port").and_then(Value::as_u64).unwrap_or(7000),
                    });
                }
            }
        }
        Ok(Data {
            tunnels,
            user,
            nodes,
            levels,
            checkin,
            node_list,
            all_nodes,
            server,
        })
    }

    pub fn tunnel_config(&self, id: &str) -> Result<String, String> {
        let value = self.get(&format!("/api/tunnels/{id}/config"))?;
        Ok(value
            .get("toml")
            .and_then(Value::as_str)
            .unwrap_or_default()
            .to_string())
    }
}

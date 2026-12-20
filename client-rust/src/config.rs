use std::path::PathBuf;

pub const DEFAULT_PANEL: &str = "http://127.0.0.1:3592";

pub fn data_dir() -> PathBuf {
    let home = std::env::var_os("USERPROFILE")
        .or_else(|| std::env::var_os("HOME"))
        .map(PathBuf::from)
        .unwrap_or_else(|| std::env::temp_dir());
    home.join(".cloudfrp")
}

pub fn settings_path() -> PathBuf {
    data_dir().join("client-settings.json")
}

pub fn load_settings() -> (String, String) {
    let Ok(text) = std::fs::read_to_string(settings_path()) else {
        return (DEFAULT_PANEL.to_string(), String::new());
    };
    let Ok(v) = serde_json::from_str::<serde_json::Value>(&text) else {
        return (DEFAULT_PANEL.to_string(), String::new());
    };
    let panel = v
        .get("panel")
        .and_then(|value| value.as_str())
        .filter(|value| !value.trim().is_empty())
        .unwrap_or(DEFAULT_PANEL)
        .to_string();
    let user = v
        .get("username")
        .and_then(|value| value.as_str())
        .unwrap_or_default()
        .to_string();
    (panel, user)
}

pub fn save_settings(panel: &str, user: &str) {
    let _ = std::fs::create_dir_all(data_dir());
    let value = serde_json::json!({ "panel": panel, "username": user });
    if let Ok(text) = serde_json::to_string_pretty(&value) {
        let _ = std::fs::write(settings_path(), text);
    }
}

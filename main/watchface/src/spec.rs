use serde::{Deserialize, Serialize};

/// 完整表盘工程 JSON 模型（前端画布与 Rust 编译器共用）
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct WatchfaceProject {
    pub version: u32,
    pub proto_ver: u32,       // 0x0800 (10 slots) or 0x0903 (12 slots)
    pub flags_04: u32,        // header offset 0x04 (0x10000 or 0x10001)
    pub flags_14: u32,        // header offset 0x14 (0x10000)
    pub header_flag_1e: u16,  // header offset 0x1e
    pub pkg_name: String,
    pub name: String,
    pub author: String,
    pub device_type: String,
    pub watchface_type: String, // "normal" | "photoAlbum"
    pub width: u16,
    pub height: u16,
    pub themes: Vec<ThemeSpec>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ThemeSpec {
    pub id: String,
    pub name: String,
    pub is_aod: bool,
    pub type_or_bg: u32,          // 0x80000000 normal, 0x820000xx photoAlbum
    pub preview_image: Option<String>, // relative path under assets/
    pub layers: Vec<LayerSpec>,
    pub slots: Vec<EditableSlotSpec>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct EditableSlotSpec {
    pub id: u32,
    pub widget_layer_ids: Vec<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct LayerSpec {
    pub id: String,
    pub name: String,
    pub kind: LayerKind,
    pub x: i16,
    pub y: i16,
    pub w: u16,
    pub h: u16,
    pub visible: bool,
    pub recolor: bool,
    /// 单图路径（Image / Pointer / ArcProgressBar / LineProgressBar）
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub image: Option<String>,
    /// 图组路径列表（Sprite / ImageNumber / ImageValues）
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub images: Vec<String>,
    /// 单位/分隔符/负号等附加单图（ImageNumber 的 unit_image_id）
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub unit_image: Option<String>,
    /// 数据源名称（如 timeHour, systemStatusBattery 等）
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub data_source: Option<String>,
    /// 原始 16-bit 数据源编码（兜底保留未知数据源）
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub data_source_code: Option<u16>,
    /// 刷新间隔（ms）
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub refresh_ms: Option<u16>,
    /// ImageNumber 参数
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub digits: Option<u8>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub align: Option<String>, // "left" | "right" | "center"
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub leading_zero: Option<bool>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub spacing: Option<i8>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub number_subtype_raw: Option<u8>,
    /// ImageValues 参数
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub value_thresholds: Vec<i32>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub value_flags: Option<u16>,
    /// Sprite 参数
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub fps: Option<u16>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub repeat_infinite: Option<bool>,
    /// Pointer / ProgressBar 参数
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub value_min: Option<i32>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub value_max: Option<i32>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub pivot_x: Option<i16>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub pivot_y: Option<i16>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub start_angle: Option<i16>, // 0.1 degree units (e.g. 3600 = 360 deg)
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub end_angle: Option<i16>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub radius: Option<u16>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub line_width: Option<u16>,
    /// Widget 参数
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub jump_app: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub jump_app_code: Option<u16>,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub children: Vec<LayerSpec>,
    /// 保留未知原始字段用于无损透传
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub raw_extra_hex: Option<String>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub enum LayerKind {
    Image,
    Sprite,
    ImageNumber,
    ImageValues,
    Pointer,
    ArcProgressBar,
    LineProgressBar,
    Widget,
}

/// 已知数据源映射表 (u16le code <-> name)
pub const DATA_SOURCES: &[(u16, &str)] = &[
    (0x1108, "timeHour"),
    (0x1110, "timeMinute"),
    (0x1118, "timeSecond"),
    (0x1210, "dateMonth"),
    (0x1218, "dateDay"),
    (0x1220, "dateWeek"),
    (0x1230, "dateLunarMonth"),
    (0x1238, "dateLunarDay"),
    (0x1310, "miscIsPM"),
    (0x2108, "healthStepCount"),
    (0x2110, "healthStepProgress"),
    (0x2208, "healthHeartRate"),
    (0x2308, "healthCalorieValue"),
    (0x2310, "healthCalorieProgress"),
    (0x2608, "healthPressureIndex"),
    (0x2808, "healthSleepDuration"),
    (0x2818, "healthSleepTargetProgress"),
    (0x3120, "weatherCurrentTempature_temp"),
    (0x3130, "weatherCurrentWeather"),
    (0x3218, "weatherTodayTemperatureMin_temp"),
    (0x3220, "weatherTodayTemperatureMax_temp"),
    (0x4108, "systemStatusBattery"),
    (0x4110, "systemStatusCharge"),
];

pub fn data_source_name(code: u16) -> Option<&'static str> {
    DATA_SOURCES.iter().find(|(c, _)| *c == code).map(|(_, n)| *n)
}

pub fn data_source_code(name: &str) -> Option<u16> {
    DATA_SOURCES.iter().find(|(_, n)| *n == name).map(|(c, _)| *c)
}

/// 已知跳转应用映射表 (app_id = jump_code >> 4 <-> name)
pub const JUMP_APPS: &[(u16, &str)] = &[
    (0x100, "none"),
    (0x103, "pressure"),
    (0x105, "heartrate"),
    (0x10c, "sleep"),
    (0x113, "activities"),
    (0x115, "media"),
    (0x116, "settings"),
    (0x11c, "remoteCamera"),
    (0x11e, "alipay"),
    (0x121, "weather"),
    (0x125, "wxpay"),
    (0x128, "alarm"),
    (0x12d, "voiceAssistant"),
    (0x500, "group"),
];

pub fn jump_app_name(code: u16) -> Option<&'static str> {
    let app_id = code >> 4;
    JUMP_APPS.iter().find(|(id, _)| *id == app_id).map(|(_, n)| *n)
}

pub fn jump_app_code(name: &str) -> u16 {
    if let Some((id, _)) = JUMP_APPS.iter().find(|(_, n)| *n == name) {
        if *id == 0x500 {
            return 0x5000;
        }
        return (*id << 4) | 0x03;
    }
    0x5000
}

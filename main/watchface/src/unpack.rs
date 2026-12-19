use crate::rle::{decode_rle, indexed8_to_rgba, save_rgba_png};
use crate::spec::*;
use std::collections::HashMap;
use std::fs;
use std::path::Path;

pub const BIN_MAGIC: u32 = 0x1234_A55A;

#[derive(Debug, Clone)]
struct IndexEntry {
    id: u32,
    _flags: u32,
    offset: usize,
    size: usize,
}

fn read_u16(buf: &[u8], off: usize) -> u16 {
    u16::from_le_bytes([buf[off], buf[off + 1]])
}
fn read_i16(buf: &[u8], off: usize) -> i16 {
    i16::from_le_bytes([buf[off], buf[off + 1]])
}
fn read_u32(buf: &[u8], off: usize) -> u32 {
    u32::from_le_bytes([buf[off], buf[off + 1], buf[off + 2], buf[off + 3]])
}
fn read_i32(buf: &[u8], off: usize) -> i32 {
    i32::from_le_bytes([buf[off], buf[off + 1], buf[off + 2], buf[off + 3]])
}
fn read_cstr(buf: &[u8], off: usize, len: usize) -> String {
    let slice = &buf[off..off + len];
    let end = slice.iter().position(|&b| b == 0).unwrap_or(len);
    String::from_utf8_lossy(&slice[..end]).to_string()
}

fn hex_encode(bytes: &[u8]) -> String {
    bytes.iter().map(|b| format!("{:02x}", b)).collect()
}

#[derive(Debug, serde::Serialize)]
pub struct InspectSummary {
    pub proto_ver: String,
    pub num_slots: usize,
    pub pkg_name: String,
    pub name: String,
    pub theme_count: usize,
    pub file_size: usize,
    pub themes: Vec<InspectTheme>,
}

#[derive(Debug, serde::Serialize)]
pub struct InspectTheme {
    pub index: usize,
    pub name: String,
    pub is_aod: bool,
    pub type_or_bg: String,
    pub slot_counts: Vec<(usize, usize)>,
}

pub fn inspect_bin(bin_path: &Path) -> Result<InspectSummary, String> {
    let buf = fs::read(bin_path).map_err(|e| format!("read {:?}: {}", bin_path, e))?;
    if buf.len() < 0xa8 {
        return Err("File too small to be resource.bin".into());
    }
    let magic = read_u32(&buf, 0);
    if magic != BIN_MAGIC {
        return Err(format!("Bad magic 0x{:08x}, expected 0x1234a55a", magic));
    }
    let proto_ver = read_u32(&buf, 0x10);
    let num_slots = if proto_ver >= 0x900 { 12 } else { 10 };
    let theme_hdr_size = 8 + num_slots * 8 + 64 + 8;
    let theme_count = read_u16(&buf, 0x1c) as usize;
    let pkg_name = read_cstr(&buf, 0x28, 64);
    let name = read_cstr(&buf, 0x68, 64);

    let mut themes = Vec::with_capacity(theme_count);
    for t in 0..theme_count {
        let off = 0xa8 + t * theme_hdr_size;
        if off + theme_hdr_size > buf.len() {
            return Err(format!("Theme {} header out of bounds", t));
        }
        let type_or_bg = read_u32(&buf, off);
        let mut slot_counts = Vec::new();
        for s in 0..num_slots {
            let cnt = read_u32(&buf, off + 8 + s * 8) as usize;
            if cnt > 0 {
                slot_counts.push((s, cnt));
            }
        }
        let name_off = off + 8 + num_slots * 8;
        let t_name = read_cstr(&buf, name_off, 64);
        let is_aod = read_u32(&buf, name_off + 68) != 0;
        themes.push(InspectTheme {
            index: t,
            name: t_name,
            is_aod,
            type_or_bg: format!("0x{:08x}", type_or_bg),
            slot_counts,
        });
    }

    Ok(InspectSummary {
        proto_ver: format!("0x{:04x}", proto_ver),
        num_slots,
        pkg_name,
        name,
        theme_count,
        file_size: buf.len(),
        themes,
    })
}

/// 解码单个图片块（12字节头 + RLE数据）并保存为 PNG，返回 (rel_path, w, h, recolor)
fn extract_single_image(
    buf: &[u8],
    off: usize,
    assets_dir: &Path,
    filename: &str,
    cache: &mut HashMap<usize, (String, u16, u16, bool)>,
) -> Result<(String, u16, u16, bool), String> {
    if let Some(cached) = cache.get(&off) {
        return Ok(cached.clone());
    }
    if off + 12 > buf.len() {
        return Err(format!("Image header out of bounds at 0x{:x}", off));
    }
    let _fmt = buf[off];
    let flg = buf[off + 1];
    let w = read_u16(buf, off + 4);
    let h = read_u16(buf, off + 6);
    let dsz = read_u32(buf, off + 8) as usize;
    if off + 12 + dsz > buf.len() {
        return Err(format!("Image data out of bounds at 0x{:x}", off));
    }
    let (pal, idx) = decode_rle(&buf[off + 12..off + 12 + dsz], w, h)?;
    let rgba = indexed8_to_rgba(&pal, &idx);
    let out_path = assets_dir.join(filename);
    save_rgba_png(&out_path, w, h, &rgba)?;
    let recolor = (flg & 0x01) != 0;
    let res = (filename.to_string(), w, h, recolor);
    cache.insert(off, res.clone());
    Ok(res)
}

/// 解码图组块（12字节头 + count*4长度表 + 子图RLE数据）并保存为 PNG，返回 (paths, w, h, recolor)
fn extract_image_array(
    buf: &[u8],
    off: usize,
    assets_dir: &Path,
    prefix: &str,
    cache: &mut HashMap<usize, (Vec<String>, u16, u16, bool)>,
) -> Result<(Vec<String>, u16, u16, bool), String> {
    if let Some(cached) = cache.get(&off) {
        return Ok(cached.clone());
    }
    if off + 12 > buf.len() {
        return Err(format!("ImageArray header out of bounds at 0x{:x}", off));
    }
    let _fmt = buf[off];
    let cnt = buf[off + 1] as usize;
    let flg = buf[off + 2];
    let w = read_u16(buf, off + 4);
    let h = read_u16(buf, off + 6);
    let recolor = (flg & 0x01) != 0;

    let mut cur = off + 12 + cnt * 4;
    let mut paths = Vec::with_capacity(cnt);
    for k in 0..cnt {
        let sub_sz = read_u32(buf, off + 12 + k * 4) as usize;
        if cur + sub_sz > buf.len() {
            return Err(format!("ImageArray[{}] sub-image {} out of bounds", off, k));
        }
        let (pal, idx) = decode_rle(&buf[cur..cur + sub_sz], w, h)?;
        let rgba = indexed8_to_rgba(&pal, &idx);
        let fname = format!("{}_{:02}.png", prefix, k);
        save_rgba_png(&assets_dir.join(&fname), w, h, &rgba)?;
        paths.push(fname);
        cur += sub_sz;
    }
    let res = (paths, w, h, recolor);
    cache.insert(off, res.clone());
    Ok(res)
}

pub fn unpack_bin(bin_path: &Path, out_dir: &Path) -> Result<WatchfaceProject, String> {
    let buf = fs::read(bin_path).map_err(|e| format!("read {:?}: {}", bin_path, e))?;
    if buf.len() < 0xa8 {
        return Err("File too small".into());
    }
    if read_u32(&buf, 0) != BIN_MAGIC {
        return Err("Invalid resource.bin magic".into());
    }

    let assets_dir = out_dir.join("assets");
    fs::create_dir_all(&assets_dir).map_err(|e| format!("mkdir assets: {}", e))?;

    let flags_04 = read_u32(&buf, 0x04);
    let proto_ver = read_u32(&buf, 0x10);
    let flags_14 = read_u32(&buf, 0x14);
    let num_slots = if proto_ver >= 0x900 { 12 } else { 10 };
    let theme_hdr_size = 8 + num_slots * 8 + 64 + 8;
    let theme_count = read_u16(&buf, 0x1c) as usize;
    let header_flag_1e = read_u16(&buf, 0x1e);
    let pkg_name = read_cstr(&buf, 0x28, 64);
    let name = read_cstr(&buf, 0x68, 64);

    let mut single_cache: HashMap<usize, (String, u16, u16, bool)> = HashMap::new();
    let mut array_cache: HashMap<usize, (Vec<String>, u16, u16, bool)> = HashMap::new();
    let mut canvas_w: u16 = 432;
    let mut canvas_h: u16 = 514;
    let mut is_photo_album = false;

    let mut themes = Vec::with_capacity(theme_count);
    let mut layer_seq: usize = 0;

    for t in 0..theme_count {
        let off = 0xa8 + t * theme_hdr_size;
        let type_or_bg = read_u32(&buf, off);
        if (type_or_bg & 0xff00_0000) == 0x8200_0000 {
            is_photo_album = true;
        }
        let preview_off = read_u32(&buf, off + 4) as usize;

        let mut slot_maps: Vec<HashMap<u32, IndexEntry>> = vec![HashMap::new(); num_slots];
        let mut slot_lists: Vec<Vec<IndexEntry>> = vec![Vec::new(); num_slots];
        for s in 0..num_slots {
            let cnt = read_u32(&buf, off + 8 + s * 8) as usize;
            let tbl = read_u32(&buf, off + 12 + s * 8) as usize;
            for i in 0..cnt {
                let eo = tbl + i * 16;
                let entry = IndexEntry {
                    id: read_u32(&buf, eo),
                    _flags: read_u32(&buf, eo + 4),
                    offset: read_u32(&buf, eo + 8) as usize,
                    size: read_u32(&buf, eo + 12) as usize,
                };
                slot_maps[s].insert(entry.id, entry.clone());
                slot_lists[s].push(entry);
            }
        }

        let name_off = off + 8 + num_slots * 8;
        let t_name = read_cstr(&buf, name_off, 64);
        let is_aod = read_u32(&buf, name_off + 68) != 0;

        // 提取预览图
        let preview_image = if preview_off > 0 && preview_off < buf.len() {
            let fname = format!("preview_t{}.png", t);
            match extract_single_image(&buf, preview_off, &assets_dir, &fname, &mut single_cache) {
                Ok((rel, pw, ph, _)) => {
                    canvas_w = pw;
                    canvas_h = ph;
                    Some(rel)
                }
                Err(_) => None,
            }
        } else {
            None
        };

        // 预先提取本 theme 的 Slot 2 单图与 Slot 3 图组
        let mut img_by_id: HashMap<u32, (String, u16, u16, bool)> = HashMap::new();
        for e in &slot_lists[2] {
            let fname = format!("img_{:08x}.png", e.id);
            if let Ok(info) = extract_single_image(&buf, e.offset, &assets_dir, &fname, &mut single_cache) {
                img_by_id.insert(e.id, info);
            }
        }
        let mut arr_by_id: HashMap<u32, (Vec<String>, u16, u16, bool)> = HashMap::new();
        for e in &slot_lists[3] {
            let prefix = format!("arr_{:08x}", e.id);
            if let Ok(info) = extract_image_array(&buf, e.offset, &assets_dir, &prefix, &mut array_cache) {
                arr_by_id.insert(e.id, info);
            }
        }

        // 递归构造单个节点 (根据 target_id)
        let mut build_node = |target_id: u32, x: i16, y: i16, seq: &mut usize| -> Option<LayerSpec> {
            build_layer_from_id(
                &buf,
                target_id,
                x,
                y,
                &slot_maps,
                &img_by_id,
                &arr_by_id,
                seq,
            )
        };

        let mut layers = Vec::new();
        let mut widget_uid_to_layer_id: HashMap<u32, String> = HashMap::new();

        for e in &slot_lists[0] {
            if e.offset + 16 > buf.len() {
                continue;
            }
            let target_id = read_u32(&buf, e.offset);
            let x = read_i16(&buf, e.offset + 4);
            let y = read_i16(&buf, e.offset + 6);
            if let Some(layer) = build_node(target_id, x, y, &mut layer_seq) {
                if (target_id >> 24) == 0x09 {
                    widget_uid_to_layer_id.insert(target_id, layer.id.clone());
                }
                layers.push(layer);
            }
        }

        // 解析 Slot 8 (可编辑插槽)
        let mut editable_slots = Vec::new();
        if num_slots > 8 {
            for e in &slot_lists[8] {
                if e.offset + 4 > buf.len() {
                    continue;
                }
                let cnt = read_u32(&buf, e.offset) as usize;
                let mut wids = Vec::new();
                for k in 0..cnt {
                    if e.offset + 4 + (k + 1) * 4 <= buf.len() {
                        let wid = read_u32(&buf, e.offset + 4 + k * 4);
                        if let Some(lid) = widget_uid_to_layer_id.get(&wid) {
                            wids.push(lid.clone());
                        } else {
                            // 若插槽内的 Widget 不在 Slot 0，也将其解析加入 layers (visible=false)
                            if let Some(mut extra_w) = build_layer_from_id(
                                &buf,
                                wid,
                                0,
                                0,
                                &slot_maps,
                                &img_by_id,
                                &arr_by_id,
                                &mut layer_seq,
                            ) {
                                extra_w.visible = false;
                                let lid = extra_w.id.clone();
                                widget_uid_to_layer_id.insert(wid, lid.clone());
                                layers.push(extra_w);
                                wids.push(lid);
                            }
                        }
                    }
                }
                editable_slots.push(EditableSlotSpec {
                    id: e.id,
                    widget_layer_ids: wids,
                });
            }
        }

        themes.push(ThemeSpec {
            id: format!("theme_{}", t),
            name: if t_name.is_empty() {
                if is_aod { format!("息屏{}", t + 1) } else { format!("样式{}", t + 1) }
            } else {
                t_name
            },
            is_aod,
            type_or_bg,
            preview_image,
            layers,
            slots: editable_slots,
        });
    }

    let project = WatchfaceProject {
        version: 1,
        proto_ver,
        flags_04,
        flags_14,
        header_flag_1e,
        pkg_name,
        name,
        author: String::new(),
        device_type: "P65".to_string(),
        watchface_type: if is_photo_album { "photoAlbum" } else { "normal" }.to_string(),
        width: canvas_w,
        height: canvas_h,
        themes,
    };

    let json = serde_json::to_string_pretty(&project).map_err(|e| format!("serialize json: {}", e))?;
    fs::write(out_dir.join("project.json"), json).map_err(|e| format!("write project.json: {}", e))?;
    Ok(project)
}

#[allow(clippy::too_many_arguments)]
fn build_layer_from_id(
    buf: &[u8],
    target_id: u32,
    x: i16,
    y: i16,
    slot_maps: &[HashMap<u32, IndexEntry>],
    img_by_id: &HashMap<u32, (String, u16, u16, bool)>,
    arr_by_id: &HashMap<u32, (Vec<String>, u16, u16, bool)>,
    seq: &mut usize,
) -> Option<LayerSpec> {
    let slot = (target_id >> 24) as usize;
    *seq += 1;
    let lid = format!("layer_{}", *seq);

    match slot {
        2 => {
            let (fname, w, h, recolor) = img_by_id.get(&target_id)?.clone();
            Some(LayerSpec {
                id: lid,
                name: format!("图片 {:02x}", target_id & 0xff),
                kind: LayerKind::Image,
                x,
                y,
                w,
                h,
                visible: true,
                recolor,
                image: Some(fname),
                images: vec![],
                unit_image: None,
                data_source: None,
                data_source_code: None,
                refresh_ms: None,
                digits: None,
                align: None,
                leading_zero: None,
                spacing: None,
                number_subtype_raw: None,
                value_thresholds: vec![],
                value_flags: None,
                fps: None,
                repeat_infinite: None,
                value_min: None,
                value_max: None,
                pivot_x: None,
                pivot_y: None,
                start_angle: None,
                end_angle: None,
                radius: None,
                line_width: None,
                jump_app: None,
                jump_app_code: None,
                children: vec![],
                raw_extra_hex: None,
            })
        }
        4 => {
            let e = slot_maps.get(4)?.get(&target_id)?;
            if e.offset + 16 > buf.len() {
                return None;
            }
            let d = &buf[e.offset..e.offset + e.size];
            let infinite = d[0] != 0;
            let interval_ms = read_u16(d, 2).max(16);
            let fps = (1000 / interval_ms as u32).max(1) as u16;
            let arr_id = read_u32(d, 8);
            let (images, w, h, recolor) = arr_by_id.get(&arr_id).cloned().unwrap_or((vec![], 100, 100, false));
            Some(LayerSpec {
                id: lid,
                name: format!("序列帧动画 {:02x}", target_id & 0xff),
                kind: LayerKind::Sprite,
                x,
                y,
                w,
                h,
                visible: true,
                recolor,
                image: None,
                images,
                unit_image: None,
                data_source: None,
                data_source_code: None,
                refresh_ms: Some(interval_ms),
                digits: None,
                align: None,
                leading_zero: None,
                spacing: None,
                number_subtype_raw: None,
                value_thresholds: vec![],
                value_flags: None,
                fps: Some(fps),
                repeat_infinite: Some(infinite),
                value_min: None,
                value_max: None,
                pivot_x: None,
                pivot_y: None,
                start_angle: None,
                end_angle: None,
                radius: None,
                line_width: None,
                jump_app: None,
                jump_app_code: None,
                children: vec![],
                raw_extra_hex: None,
            })
        }
        7 => {
            let e = slot_maps.get(7)?.get(&target_id)?;
            if e.offset + 16 > buf.len() {
                return None;
            }
            let d = &buf[e.offset..e.offset + e.size];
            let ds_code = read_u16(d, 0);
            let ds_name = data_source_name(ds_code).map(|s| s.to_string());
            let b2 = d[2];
            let b3 = d[3];
            let subtype = b3 & 0xf0;
            let refresh_ms = read_u16(d, 6);
            let res_id = read_u32(d, 8);

            match subtype {
                0x10 => {
                    // ImageNumber (20 bytes)
                    let (images, w, h, recolor) = arr_by_id.get(&res_id).cloned().unwrap_or((vec![], 24, 36, false));
                    let align_bits = b3 & 0x03;
                    let align = match align_bits {
                        1 => "right",
                        2 => "center",
                        _ => "left",
                    }
                    .to_string();
                    let leading_zero = (b3 & 0x04) != 0;
                    let spacing = if d.len() > 13 { d[13] as i8 } else { 0 };
                    let unit_id = if d.len() >= 20 { read_u32(d, 16) } else { 0 };
                    let unit_image = if unit_id != 0 {
                        img_by_id.get(&unit_id).map(|x| x.0.clone())
                    } else {
                        None
                    };
                    Some(LayerSpec {
                        id: lid,
                        name: format!("数字 {}", ds_name.as_deref().unwrap_or("data")),
                        kind: LayerKind::ImageNumber,
                        x,
                        y,
                        w,
                        h,
                        visible: true,
                        recolor,
                        image: None,
                        images,
                        unit_image,
                        data_source: ds_name,
                        data_source_code: Some(ds_code),
                        refresh_ms: Some(refresh_ms),
                        digits: Some(b2),
                        align: Some(align),
                        leading_zero: Some(leading_zero),
                        spacing: Some(spacing),
                        number_subtype_raw: Some(b3),
                        value_thresholds: vec![],
                        value_flags: None,
                        fps: None,
                        repeat_infinite: None,
                        value_min: None,
                        value_max: None,
                        pivot_x: None,
                        pivot_y: None,
                        start_angle: None,
                        end_angle: None,
                        radius: None,
                        line_width: None,
                        jump_app: None,
                        jump_app_code: None,
                        children: vec![],
                        raw_extra_hex: None,
                    })
                }
                0x20 => {
                    // ImageValues (16B header + N*4 thresholds)
                    let (images, w, h, recolor) = arr_by_id.get(&res_id).cloned().unwrap_or((vec![], 48, 48, false));
                    let value_flags = read_u16(d, 12);
                    let mut thresholds = Vec::new();
                    let mut p = 16;
                    while p + 4 <= d.len() {
                        thresholds.push(read_i32(d, p));
                        p += 4;
                    }
                    Some(LayerSpec {
                        id: lid,
                        name: format!("状态图组 {}", ds_name.as_deref().unwrap_or("data")),
                        kind: LayerKind::ImageValues,
                        x,
                        y,
                        w,
                        h,
                        visible: true,
                        recolor,
                        image: None,
                        images,
                        unit_image: None,
                        data_source: ds_name,
                        data_source_code: Some(ds_code),
                        refresh_ms: Some(refresh_ms),
                        digits: None,
                        align: None,
                        leading_zero: None,
                        spacing: None,
                        number_subtype_raw: None,
                        value_thresholds: thresholds,
                        value_flags: Some(value_flags),
                        fps: None,
                        repeat_infinite: None,
                        value_min: None,
                        value_max: None,
                        pivot_x: None,
                        pivot_y: None,
                        start_angle: None,
                        end_angle: None,
                        radius: None,
                        line_width: None,
                        jump_app: None,
                        jump_app_code: None,
                        children: vec![],
                        raw_extra_hex: None,
                    })
                }
                0x30 => {
                    // Pointer (32 bytes)
                    let (fname, w, h, recolor) = img_by_id.get(&res_id).cloned().unwrap_or((String::new(), 20, 80, false));
                    let value_min = if d.len() >= 16 { read_i32(d, 12) } else { 0 };
                    let value_max = if d.len() >= 20 { read_i32(d, 16) } else { 60 };
                    let pivot_x = if d.len() >= 22 { read_i16(d, 20) } else { (w / 2) as i16 };
                    let pivot_y = if d.len() >= 24 { read_i16(d, 22) } else { (h / 2) as i16 };
                    let start_angle = if d.len() >= 26 { read_i16(d, 24) } else { 0 };
                    let end_angle = if d.len() >= 28 { read_i16(d, 26) } else { 3600 };
                    Some(LayerSpec {
                        id: lid,
                        name: format!("指针 {}", ds_name.as_deref().unwrap_or("pointer")),
                        kind: LayerKind::Pointer,
                        x,
                        y,
                        w,
                        h,
                        visible: true,
                        recolor,
                        image: if fname.is_empty() { None } else { Some(fname) },
                        images: vec![],
                        unit_image: None,
                        data_source: ds_name,
                        data_source_code: Some(ds_code),
                        refresh_ms: Some(refresh_ms),
                        digits: None,
                        align: None,
                        leading_zero: None,
                        spacing: None,
                        number_subtype_raw: None,
                        value_thresholds: vec![],
                        value_flags: None,
                        fps: None,
                        repeat_infinite: None,
                        value_min: Some(value_min),
                        value_max: Some(value_max),
                        pivot_x: Some(pivot_x),
                        pivot_y: Some(pivot_y),
                        start_angle: Some(start_angle),
                        end_angle: Some(end_angle),
                        radius: None,
                        line_width: None,
                        jump_app: None,
                        jump_app_code: None,
                        children: vec![],
                        raw_extra_hex: if d.len() > 28 { Some(hex_encode(&d[28..])) } else { None },
                    })
                }
                0x40 | 0x50 => {
                    // ArcProgressBar (0x40) / LineProgressBar (0x50) - 40 bytes
                    let (fname, w, h, recolor) = img_by_id.get(&res_id).cloned().unwrap_or((String::new(), 100, 100, false));
                    let value_min = if d.len() >= 24 { read_i32(d, 20) } else { 0 };
                    let value_max = if d.len() >= 28 { read_i32(d, 24) } else { 100 };
                    let pivot_x = if d.len() >= 30 { read_i16(d, 28) } else { (w / 2) as i16 };
                    let pivot_y = if d.len() >= 32 { read_i16(d, 30) } else { (h / 2) as i16 };
                    let start_angle = if d.len() >= 34 { read_i16(d, 32) } else { 0 };
                    let end_angle = if d.len() >= 36 { read_i16(d, 34) } else { 3600 };
                    let radius = if d.len() >= 38 { read_u16(d, 36) } else { 50 };
                    let line_width = if d.len() >= 40 { read_u16(d, 38) } else { 12 };
                    let kind = if subtype == 0x40 {
                        LayerKind::ArcProgressBar
                    } else {
                        LayerKind::LineProgressBar
                    };
                    Some(LayerSpec {
                        id: lid,
                        name: format!(
                            "{} {}",
                            if subtype == 0x40 { "圆弧进度条" } else { "直线进度条" },
                            ds_name.as_deref().unwrap_or("progress")
                        ),
                        kind,
                        x,
                        y,
                        w,
                        h,
                        visible: true,
                        recolor,
                        image: if fname.is_empty() { None } else { Some(fname) },
                        images: vec![],
                        unit_image: None,
                        data_source: ds_name,
                        data_source_code: Some(ds_code),
                        refresh_ms: Some(refresh_ms),
                        digits: None,
                        align: None,
                        leading_zero: None,
                        spacing: None,
                        number_subtype_raw: None,
                        value_thresholds: vec![],
                        value_flags: None,
                        fps: None,
                        repeat_infinite: None,
                        value_min: Some(value_min),
                        value_max: Some(value_max),
                        pivot_x: Some(pivot_x),
                        pivot_y: Some(pivot_y),
                        start_angle: Some(start_angle),
                        end_angle: Some(end_angle),
                        radius: Some(radius),
                        line_width: Some(line_width),
                        jump_app: None,
                        jump_app_code: None,
                        children: vec![],
                        raw_extra_hex: Some(hex_encode(&d[12..d.len().min(20)])),
                    })
                }
                _ => None,
            }
        }
        9 => {
            // Widget container
            let e = slot_maps.get(9)?.get(&target_id)?;
            if e.offset + 44 > buf.len() {
                return None;
            }
            let d = &buf[e.offset..e.offset + e.size];
            let w_name = read_cstr(d, 0, 40);
            let child_cnt = read_u16(d, 40) as usize;
            let jump_code = read_u16(d, 42);
            let jump_app = jump_app_name(jump_code).map(|s| s.to_string());

            let mut children = Vec::new();
            let mut p = 44usize;
            for _ in 0..child_cnt {
                if p + 12 > d.len() {
                    break;
                }
                let cx = read_i16(d, p);
                let cy = read_i16(d, p + 2);
                let cid = read_u32(d, p + 4);
                p += 12;
                if let Some(child_layer) = build_layer_from_id(buf, cid, cx, cy, slot_maps, img_by_id, arr_by_id, seq) {
                    children.push(child_layer);
                }
            }
            let (h, w) = if p + 4 <= d.len() {
                (read_u16(d, p), read_u16(d, p + 2))
            } else {
                (60, 120)
            };
            let raw_extra_hex = if p + 4 < d.len() {
                Some(hex_encode(&d[p + 4..]))
            } else {
                None
            };

            Some(LayerSpec {
                id: lid,
                name: if w_name.is_empty() {
                    format!("组合容器 {:02x}", target_id & 0xff)
                } else {
                    w_name
                },
                kind: LayerKind::Widget,
                x,
                y,
                w,
                h,
                visible: true,
                recolor: false,
                image: None,
                images: vec![],
                unit_image: None,
                data_source: None,
                data_source_code: None,
                refresh_ms: None,
                digits: None,
                align: None,
                leading_zero: None,
                spacing: None,
                number_subtype_raw: None,
                value_thresholds: vec![],
                value_flags: None,
                fps: None,
                repeat_infinite: None,
                value_min: None,
                value_max: None,
                pivot_x: None,
                pivot_y: None,
                start_angle: None,
                end_angle: None,
                radius: None,
                line_width: None,
                jump_app,
                jump_app_code: Some(jump_code),
                children,
                raw_extra_hex,
            })
        }
        _ => None,
    }
}

/// 导入完整表盘文件夹：拆解 resource.bin，并用 description.xml / resources 补全元数据与额外素材
pub fn import_watchface_dir(wf_dir: &Path, out_dir: &Path) -> Result<WatchfaceProject, String> {
    let bin_path = wf_dir.join("resource.bin");
    if !bin_path.exists() {
        return Err(format!("resource.bin not found in {:?}", wf_dir));
    }
    let mut project = unpack_bin(&bin_path, out_dir)?;

    // 尝试从 description.xml 读取 author / deviceType / watchfaceType
    let desc_path = wf_dir.join("description.xml");
    if let Ok(xml) = fs::read_to_string(&desc_path) {
        if let Some(author) = extract_xml_tag(&xml, "author") {
            project.author = author;
        }
        if let Some(dev) = extract_xml_tag(&xml, "deviceType") {
            project.device_type = dev;
        }
        if let Some(wt) = extract_xml_tag(&xml, "watchfaceType") {
            project.watchface_type = wt;
        }
    }

    // 把 resources/ 下的原始 PNG 也拷贝到 assets/raw_resources/ 方便用户在素材库里直接调用
    let res_dir = wf_dir.join("resources");
    if res_dir.is_dir() {
        let extra_dir = out_dir.join("assets").join("raw_resources");
        copy_pngs_recursive(&res_dir, &res_dir, &extra_dir);
    }

    let json = serde_json::to_string_pretty(&project).map_err(|e| format!("serialize json: {}", e))?;
    fs::write(out_dir.join("project.json"), json).map_err(|e| format!("write project.json: {}", e))?;
    Ok(project)
}

fn extract_xml_tag(xml: &str, tag: &str) -> Option<String> {
    let open = format!("<{}>", tag);
    let close = format!("</{}>", tag);
    let start = xml.find(&open)? + open.len();
    let end = xml[start..].find(&close)? + start;
    Some(xml[start..end].trim().to_string())
}

fn copy_pngs_recursive(root: &Path, cur: &Path, dst_root: &Path) {
    if let Ok(entries) = fs::read_dir(cur) {
        for entry in entries.flatten() {
            let p = entry.path();
            if p.is_dir() {
                copy_pngs_recursive(root, &p, dst_root);
            } else if p.extension().and_then(|s| s.to_str()).map(|s| s.eq_ignore_ascii_case("png")).unwrap_or(false) {
                if let Ok(rel) = p.strip_prefix(root) {
                    let target = dst_root.join(rel);
                    if let Some(parent) = target.parent() {
                        let _ = fs::create_dir_all(parent);
                    }
                    let _ = fs::copy(&p, &target);
                }
            }
        }
    }
}

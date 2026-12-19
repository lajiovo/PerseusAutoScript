use crate::rle::{encode_png_to_rle, encode_rle};
use crate::spec::*;
use crate::unpack::BIN_MAGIC;
use std::collections::HashMap;
use std::fs;
use std::path::Path;

fn write_cstr(dst: &mut Vec<u8>, s: &str, fixed_len: usize) {
    let bytes = s.as_bytes();
    let copy_len = bytes.len().min(fixed_len.saturating_sub(1));
    dst.extend_from_slice(&bytes[..copy_len]);
    dst.resize(dst.len() + (fixed_len - copy_len), 0);
}

fn hex_decode(s: &str) -> Vec<u8> {
    let mut out = Vec::new();
    let bytes = s.as_bytes();
    let mut i = 0;
    while i + 1 < bytes.len() {
        if let Ok(v) = u8::from_str_radix(&s[i..i + 2], 16) {
            out.push(v);
        }
        i += 2;
    }
    out
}

struct CompiledBlob {
    id: u32,
    data: Vec<u8>,
}

/// 打包单张图片（12字节头 + RLE数据）
fn build_single_image_blob(assets_dir: &Path, rel_path: &str, recolor: bool) -> Result<Vec<u8>, String> {
    let full = assets_dir.join(rel_path);
    let (w, h, rle) = encode_png_to_rle(&full)?;
    let mut out = Vec::with_capacity(12 + rle.len());
    out.push(0x10); // indexed8
    out.push(if recolor { 0x05 } else { 0x04 }); // compressed (+ optional recolor)
    out.extend_from_slice(&0u16.to_le_bytes());
    out.extend_from_slice(&w.to_le_bytes());
    out.extend_from_slice(&h.to_le_bytes());
    out.extend_from_slice(&(rle.len() as u32).to_le_bytes());
    out.extend_from_slice(&rle);
    Ok(out)
}

/// 生成纯黑占位图块（当没有提供预览图时使用）
fn build_blank_image_blob(w: u16, h: u16) -> Vec<u8> {
    let palette = vec![0u8; 1024];
    let indices = vec![0u8; (w as usize) * (h as usize)];
    let rle = encode_rle(&palette, &indices);
    let mut out = Vec::with_capacity(12 + rle.len());
    out.push(0x10);
    out.push(0x04);
    out.extend_from_slice(&0u16.to_le_bytes());
    out.extend_from_slice(&w.to_le_bytes());
    out.extend_from_slice(&h.to_le_bytes());
    out.extend_from_slice(&(rle.len() as u32).to_le_bytes());
    out.extend_from_slice(&rle);
    out
}

/// 打包图组（12字节头 + count*4子图大小 + 子图RLE数据）
fn build_image_array_blob(assets_dir: &Path, rel_paths: &[String], recolor: bool) -> Result<Vec<u8>, String> {
    if rel_paths.is_empty() {
        return Err("ImageArray has no images".into());
    }
    let mut sub_rles = Vec::with_capacity(rel_paths.len());
    let mut first_w = 0u16;
    let mut first_h = 0u16;
    let mut total_rle_len = 0usize;
    for (idx, rp) in rel_paths.iter().enumerate() {
        let full = assets_dir.join(rp);
        let (w, h, rle) = encode_png_to_rle(&full)?;
        if idx == 0 {
            first_w = w;
            first_h = h;
        }
        total_rle_len += rle.len();
        sub_rles.push(rle);
    }
    let cnt = sub_rles.len() as u8;
    let mut out = Vec::with_capacity(12 + (cnt as usize) * 4 + total_rle_len);
    out.push(0x10);
    out.push(cnt);
    out.push(if recolor { 0x05 } else { 0x04 });
    out.push(0x00);
    out.extend_from_slice(&first_w.to_le_bytes());
    out.extend_from_slice(&first_h.to_le_bytes());
    out.extend_from_slice(&((cnt as usize * 4 + total_rle_len) as u32).to_le_bytes());
    for rle in &sub_rles {
        out.extend_from_slice(&(rle.len() as u32).to_le_bytes());
    }
    for rle in sub_rles {
        out.extend_from_slice(&rle);
    }
    Ok(out)
}

struct ThemeCompileCtx {
    s0_layouts: Vec<CompiledBlob>,
    s2_images: Vec<CompiledBlob>,
    s3_arrays: Vec<CompiledBlob>,
    s4_sprites: Vec<CompiledBlob>,
    s7_datas: Vec<CompiledBlob>,
    s8_slots: Vec<CompiledBlob>,
    s9_widgets: Vec<CompiledBlob>,
    img_dedup: HashMap<(String, bool), u32>,
    arr_dedup: HashMap<(Vec<String>, bool), u32>,
    layer_id_to_widget_uid: HashMap<String, u32>,
}

impl ThemeCompileCtx {
    fn new() -> Self {
        Self {
            s0_layouts: Vec::new(),
            s2_images: Vec::new(),
            s3_arrays: Vec::new(),
            s4_sprites: Vec::new(),
            s7_datas: Vec::new(),
            s8_slots: Vec::new(),
            s9_widgets: Vec::new(),
            img_dedup: HashMap::new(),
            arr_dedup: HashMap::new(),
            layer_id_to_widget_uid: HashMap::new(),
        }
    }

    fn alloc_single_image(&mut self, assets_dir: &Path, rel: &str, recolor: bool) -> Result<u32, String> {
        let key = (rel.to_string(), recolor);
        if let Some(&id) = self.img_dedup.get(&key) {
            return Ok(id);
        }
        let id = 0x0200_0001u32 + (self.s2_images.len() as u32);
        let blob = build_single_image_blob(assets_dir, rel, recolor)?;
        self.s2_images.push(CompiledBlob { id, data: blob });
        self.img_dedup.insert(key, id);
        Ok(id)
    }

    fn alloc_image_array(&mut self, assets_dir: &Path, rels: &[String], recolor: bool) -> Result<u32, String> {
        let key = (rels.to_vec(), recolor);
        if let Some(&id) = self.arr_dedup.get(&key) {
            return Ok(id);
        }
        let id = 0x0300_0000u32 + (self.s3_arrays.len() as u32);
        let blob = build_image_array_blob(assets_dir, rels, recolor)?;
        self.s3_arrays.push(CompiledBlob { id, data: blob });
        self.arr_dedup.insert(key, id);
        Ok(id)
    }

    fn compile_layer(&mut self, assets_dir: &Path, layer: &LayerSpec) -> Result<u32, String> {
        match layer.kind {
            LayerKind::Image => {
                let rel = layer.image.as_deref().ok_or_else(|| format!("Layer {} missing image", layer.id))?;
                self.alloc_single_image(assets_dir, rel, layer.recolor)
            }
            LayerKind::Sprite => {
                let arr_id = self.alloc_image_array(assets_dir, &layer.images, layer.recolor)?;
                let id = 0x0400_0000u32 + (self.s4_sprites.len() as u32);
                let fps = layer.fps.unwrap_or(10).max(1);
                let interval_ms = layer.refresh_ms.unwrap_or((1000 / fps as u32).max(16) as u16);
                let mut d = vec![0u8; 16];
                d[0] = if layer.repeat_infinite.unwrap_or(true) { 1 } else { 0 };
                d[1] = 1;
                d[2..4].copy_from_slice(&interval_ms.to_le_bytes());
                d[8..12].copy_from_slice(&arr_id.to_le_bytes());
                self.s4_sprites.push(CompiledBlob { id, data: d });
                Ok(id)
            }
            LayerKind::ImageNumber => {
                let arr_id = self.alloc_image_array(assets_dir, &layer.images, layer.recolor)?;
                let unit_id = if let Some(ref u) = layer.unit_image {
                    if !u.is_empty() {
                        self.alloc_single_image(assets_dir, u, layer.recolor)?
                    } else {
                        0
                    }
                } else {
                    0
                };
                let ds = layer
                    .data_source
                    .as_deref()
                    .and_then(data_source_code)
                    .or(layer.data_source_code)
                    .unwrap_or(0x1108);
                let digits = layer.digits.unwrap_or(2);
                let align_bits: u8 = match layer.align.as_deref() {
                    Some("right") => 1,
                    Some("center") => 2,
                    _ => 0,
                };
                let lz_bit: u8 = if layer.leading_zero.unwrap_or(false) { 4 } else { 0 };
                let b3 = layer.number_subtype_raw.unwrap_or(0x10 | align_bits | lz_bit);
                let refresh_ms = layer.refresh_ms.unwrap_or(1000);
                let spacing = layer.spacing.unwrap_or(0);

                let id = 0x0700_0000u32 + (self.s7_datas.len() as u32);
                let mut d = vec![0u8; 20];
                d[0..2].copy_from_slice(&ds.to_le_bytes());
                d[2] = digits;
                d[3] = b3;
                d[6..8].copy_from_slice(&refresh_ms.to_le_bytes());
                d[8..12].copy_from_slice(&arr_id.to_le_bytes());
                d[13] = spacing as u8;
                d[16..20].copy_from_slice(&unit_id.to_le_bytes());
                self.s7_datas.push(CompiledBlob { id, data: d });
                Ok(id)
            }
            LayerKind::ImageValues => {
                let arr_id = self.alloc_image_array(assets_dir, &layer.images, layer.recolor)?;
                let ds = layer
                    .data_source
                    .as_deref()
                    .and_then(data_source_code)
                    .or(layer.data_source_code)
                    .unwrap_or(0x1220);
                let refresh_ms = layer.refresh_ms.unwrap_or(0);
                let vflags = layer.value_flags.unwrap_or(0);

                let id = 0x0700_0000u32 + (self.s7_datas.len() as u32);
                let mut d = Vec::with_capacity(16 + layer.value_thresholds.len() * 4);
                d.extend_from_slice(&ds.to_le_bytes());
                d.push(0);
                d.push(0x20);
                d.extend_from_slice(&0u16.to_le_bytes());
                d.extend_from_slice(&refresh_ms.to_le_bytes());
                d.extend_from_slice(&arr_id.to_le_bytes());
                d.extend_from_slice(&vflags.to_le_bytes());
                d.extend_from_slice(&0u16.to_le_bytes());
                for &th in &layer.value_thresholds {
                    d.extend_from_slice(&th.to_le_bytes());
                }
                self.s7_datas.push(CompiledBlob { id, data: d });
                Ok(id)
            }
            LayerKind::Pointer => {
                let rel = layer.image.as_deref().ok_or_else(|| format!("Pointer {} missing image", layer.id))?;
                let img_id = self.alloc_single_image(assets_dir, rel, layer.recolor)?;
                let ds = layer
                    .data_source
                    .as_deref()
                    .and_then(data_source_code)
                    .or(layer.data_source_code)
                    .unwrap_or(0x1108);
                let refresh_ms = layer.refresh_ms.unwrap_or(1000);
                let id = 0x0700_0000u32 + (self.s7_datas.len() as u32);
                let mut d = vec![0u8; 32];
                d[0..2].copy_from_slice(&ds.to_le_bytes());
                d[3] = 0x30;
                d[6..8].copy_from_slice(&refresh_ms.to_le_bytes());
                d[8..12].copy_from_slice(&img_id.to_le_bytes());
                d[12..16].copy_from_slice(&layer.value_min.unwrap_or(0).to_le_bytes());
                d[16..20].copy_from_slice(&layer.value_max.unwrap_or(60).to_le_bytes());
                d[20..22].copy_from_slice(&layer.pivot_x.unwrap_or((layer.w / 2) as i16).to_le_bytes());
                d[22..24].copy_from_slice(&layer.pivot_y.unwrap_or((layer.h / 2) as i16).to_le_bytes());
                d[24..26].copy_from_slice(&layer.start_angle.unwrap_or(0).to_le_bytes());
                d[26..28].copy_from_slice(&layer.end_angle.unwrap_or(3600).to_le_bytes());
                if let Some(ref extra) = layer.raw_extra_hex {
                    let eb = hex_decode(extra);
                    let n = eb.len().min(4);
                    d[28..28 + n].copy_from_slice(&eb[..n]);
                }
                self.s7_datas.push(CompiledBlob { id, data: d });
                Ok(id)
            }
            LayerKind::ArcProgressBar | LayerKind::LineProgressBar => {
                let rel = layer.image.as_deref().ok_or_else(|| format!("ProgressBar {} missing image", layer.id))?;
                let img_id = self.alloc_single_image(assets_dir, rel, layer.recolor)?;
                let ds = layer
                    .data_source
                    .as_deref()
                    .and_then(data_source_code)
                    .or(layer.data_source_code)
                    .unwrap_or(0x2110);
                let refresh_ms = layer.refresh_ms.unwrap_or(1000);
                let id = 0x0700_0000u32 + (self.s7_datas.len() as u32);
                let mut d = vec![0u8; 40];
                d[0..2].copy_from_slice(&ds.to_le_bytes());
                d[3] = if layer.kind == LayerKind::ArcProgressBar { 0x40 } else { 0x50 };
                d[6..8].copy_from_slice(&refresh_ms.to_le_bytes());
                d[8..12].copy_from_slice(&img_id.to_le_bytes());
                if let Some(ref extra) = layer.raw_extra_hex {
                    let eb = hex_decode(extra);
                    let n = eb.len().min(8);
                    d[12..12 + n].copy_from_slice(&eb[..n]);
                }
                d[20..24].copy_from_slice(&layer.value_min.unwrap_or(0).to_le_bytes());
                d[24..28].copy_from_slice(&layer.value_max.unwrap_or(100).to_le_bytes());
                d[28..30].copy_from_slice(&layer.pivot_x.unwrap_or((layer.w / 2) as i16).to_le_bytes());
                d[30..32].copy_from_slice(&layer.pivot_y.unwrap_or((layer.h / 2) as i16).to_le_bytes());
                d[32..34].copy_from_slice(&layer.start_angle.unwrap_or(0).to_le_bytes());
                d[34..36].copy_from_slice(&layer.end_angle.unwrap_or(3600).to_le_bytes());
                d[36..38].copy_from_slice(&layer.radius.unwrap_or(50).to_le_bytes());
                d[38..40].copy_from_slice(&layer.line_width.unwrap_or(12).to_le_bytes());
                self.s7_datas.push(CompiledBlob { id, data: d });
                Ok(id)
            }
            LayerKind::Widget => {
                let mut child_entries = Vec::with_capacity(layer.children.len());
                for ch in &layer.children {
                    let cid = self.compile_layer(assets_dir, ch)?;
                    child_entries.push((ch.x, ch.y, cid));
                }
                let id = 0x0900_0000u32 + (self.s9_widgets.len() as u32);
                let mut d = Vec::with_capacity(48 + child_entries.len() * 12);
                write_cstr(&mut d, &layer.name, 40);
                d.extend_from_slice(&(child_entries.len() as u16).to_le_bytes());
                let jump_code = layer
                    .jump_app_code
                    .unwrap_or_else(|| jump_app_code(layer.jump_app.as_deref().unwrap_or("group")));
                d.extend_from_slice(&jump_code.to_le_bytes());
                for (cx, cy, cid) in child_entries {
                    d.extend_from_slice(&cx.to_le_bytes());
                    d.extend_from_slice(&cy.to_le_bytes());
                    d.extend_from_slice(&cid.to_le_bytes());
                    d.extend_from_slice(&0u32.to_le_bytes());
                }
                d.extend_from_slice(&layer.h.to_le_bytes());
                d.extend_from_slice(&layer.w.to_le_bytes());
                if let Some(ref extra) = layer.raw_extra_hex {
                    d.extend_from_slice(&hex_decode(extra));
                }
                self.s9_widgets.push(CompiledBlob { id, data: d });
                self.layer_id_to_widget_uid.insert(layer.id.clone(), id);
                Ok(id)
            }
        }
    }
}

/// 将 project.json + assets/ 编译打包为 resource.bin
pub fn pack_project(project_dir: &Path, out_bin: &Path) -> Result<usize, String> {
    let proj_json = fs::read_to_string(project_dir.join("project.json"))
        .map_err(|e| format!("read project.json: {}", e))?;
    let project: WatchfaceProject =
        serde_json::from_str(&proj_json).map_err(|e| format!("parse project.json: {}", e))?;
    let assets_dir = project_dir.join("assets");

    if project.themes.is_empty() {
        return Err("Project must have at least one theme".into());
    }

    // 统一使用 0x0903 (12 slots) 协议，若原项目是 0x0800 且不含 Slot 8 可保持 0x0800
    let has_slots = project.themes.iter().any(|t| !t.slots.is_empty());
    let proto_ver = if has_slots || project.proto_ver >= 0x900 {
        0x0903u32
    } else {
        0x0800u32
    };
    let num_slots: usize = if proto_ver >= 0x900 { 12 } else { 10 };
    let theme_hdr_size: usize = 8 + num_slots * 8 + 64 + 8;

    // 1. 编译每个 Theme 的对象与预览图
    let mut compiled_themes: Vec<(ThemeSpec, ThemeCompileCtx, Option<Vec<u8>>)> = Vec::new();
    for theme in &project.themes {
        let mut ctx = ThemeCompileCtx::new();
        for layer in &theme.layers {
            if !layer.visible && layer.kind != LayerKind::Widget {
                continue;
            }
            let target_id = ctx.compile_layer(&assets_dir, layer)?;
            if layer.visible {
                let lid = ctx.s0_layouts.len() as u32;
                let mut lay = vec![0u8; 16];
                lay[0..4].copy_from_slice(&target_id.to_le_bytes());
                lay[4..6].copy_from_slice(&layer.x.to_le_bytes());
                lay[6..8].copy_from_slice(&layer.y.to_le_bytes());
                ctx.s0_layouts.push(CompiledBlob { id: lid, data: lay });
            }
        }
        // 编译可编辑插槽 Slot 8
        if num_slots > 8 {
            for sl in &theme.slots {
                let mut d = Vec::new();
                let mut resolved = Vec::new();
                for wid_str in &sl.widget_layer_ids {
                    if let Some(&uid) = ctx.layer_id_to_widget_uid.get(wid_str) {
                        resolved.push(uid);
                    }
                }
                d.extend_from_slice(&(resolved.len() as u32).to_le_bytes());
                for uid in resolved {
                    d.extend_from_slice(&uid.to_le_bytes());
                }
                let sid = 0x0800_0000u32 + (ctx.s8_slots.len() as u32);
                ctx.s8_slots.push(CompiledBlob { id: sid, data: d });
            }
        }

        // 预览图（仅非 AOD 生成）
        let preview_blob = if !theme.is_aod {
            if let Some(ref p) = theme.preview_image {
                let full = assets_dir.join(p);
                if full.exists() {
                    Some(build_single_image_blob(&assets_dir, p, false)?)
                } else {
                    Some(build_blank_image_blob(project.width, project.height))
                }
            } else {
                Some(build_blank_image_blob(project.width, project.height))
            }
        } else {
            None
        };

        compiled_themes.push((theme.clone(), ctx, preview_blob));
    }

    // 2. 布局二进制偏移：
    // [File Header 0xA8]
    // [Theme Headers: theme_count * theme_hdr_size]
    // [All Index Tables (16B each)]
    // [Slot 0 Layout Blobs (16B each)]
    // [Preview Images + Slot 2 Images + Slot 3 ImageArrays + Slot 4/7/8/9 Objects]
    let header_and_themes_len = 0xa8 + compiled_themes.len() * theme_hdr_size;

    // 计算索引表总大小
    let mut index_tables_len = 0usize;
    let mut s0_data_len = 0usize;
    for (_, ctx, _) in &compiled_themes {
        let counts = [
            ctx.s0_layouts.len(),
            0,
            ctx.s2_images.len(),
            ctx.s3_arrays.len(),
            ctx.s4_sprites.len(),
            0,
            0,
            ctx.s7_datas.len(),
            if num_slots > 8 { ctx.s8_slots.len() } else { 0 },
            ctx.s9_widgets.len(),
        ];
        let total_entries: usize = counts.iter().sum();
        index_tables_len += total_entries * 16;
        s0_data_len += ctx.s0_layouts.len() * 16;
    }

    let s0_base = header_and_themes_len + index_tables_len;
    let blob_base = s0_base + s0_data_len;

    // 为所有 blob 分配偏移（并拼接到 blob_section）
    let mut blob_section: Vec<u8> = Vec::new();
    let mut s0_section: Vec<u8> = Vec::new();
    let mut index_section: Vec<u8> = Vec::new();
    let mut theme_headers_section: Vec<u8> = Vec::new();

    let mut first_preview_off: u32 = 0;

    for (ti, (theme, ctx, preview_blob)) in compiled_themes.into_iter().enumerate() {
        let preview_off = if let Some(pb) = preview_blob {
            let off = (blob_base + blob_section.len()) as u32;
            blob_section.extend_from_slice(&pb);
            if ti == 0 {
                first_preview_off = off;
            }
            off
        } else {
            0
        };

        // 按槽位写入索引表与数据
        let mut slot_meta: Vec<(u32, u32)> = vec![(0, 0); num_slots];

        let mut write_slot = |slot_idx: usize, blobs: &[CompiledBlob], to_s0: bool| {
            let tbl_off = (header_and_themes_len + index_section.len()) as u32;
            slot_meta[slot_idx] = (blobs.len() as u32, tbl_off);
            for b in blobs {
                let data_off = if to_s0 {
                    let o = (s0_base + s0_section.len()) as u32;
                    s0_section.extend_from_slice(&b.data);
                    o
                } else {
                    let o = (blob_base + blob_section.len()) as u32;
                    blob_section.extend_from_slice(&b.data);
                    o
                };
                index_section.extend_from_slice(&b.id.to_le_bytes());
                index_section.extend_from_slice(&0u32.to_le_bytes());
                index_section.extend_from_slice(&data_off.to_le_bytes());
                index_section.extend_from_slice(&(b.data.len() as u32).to_le_bytes());
            }
        };

        write_slot(0, &ctx.s0_layouts, true);
        write_slot(1, &[], false);
        write_slot(2, &ctx.s2_images, false);
        write_slot(3, &ctx.s3_arrays, false);
        write_slot(4, &ctx.s4_sprites, false);
        write_slot(5, &[], false);
        write_slot(6, &[], false);
        write_slot(7, &ctx.s7_datas, false);
        if num_slots > 8 {
            write_slot(8, &ctx.s8_slots, false);
        }
        write_slot(9, &ctx.s9_widgets, false);
        for extra_s in 10..num_slots {
            write_slot(extra_s, &[], false);
        }

        // 写 Theme Header
        theme_headers_section.extend_from_slice(&theme.type_or_bg.to_le_bytes());
        theme_headers_section.extend_from_slice(&preview_off.to_le_bytes());
        for s in 0..num_slots {
            theme_headers_section.extend_from_slice(&slot_meta[s].0.to_le_bytes());
            theme_headers_section.extend_from_slice(&slot_meta[s].1.to_le_bytes());
        }
        write_cstr(&mut theme_headers_section, &theme.name, 64);
        theme_headers_section.extend_from_slice(&0u32.to_le_bytes());
        theme_headers_section.extend_from_slice(&(if theme.is_aod { 1u32 } else { 0u32 }).to_le_bytes());
    }

    // 3. 写 File Header (0xA8 = 168 bytes)
    let mut header = Vec::with_capacity(0xa8);
    header.extend_from_slice(&BIN_MAGIC.to_le_bytes());
    header.extend_from_slice(&project.flags_04.to_le_bytes());
    header.extend_from_slice(&0u32.to_le_bytes());
    header.extend_from_slice(&0u32.to_le_bytes());
    header.extend_from_slice(&proto_ver.to_le_bytes());
    header.extend_from_slice(&project.flags_14.to_le_bytes());
    header.extend_from_slice(&0u32.to_le_bytes());
    header.extend_from_slice(&(project.themes.len() as u16).to_le_bytes());
    header.extend_from_slice(&project.header_flag_1e.to_le_bytes());
    header.extend_from_slice(&first_preview_off.to_le_bytes());
    header.extend_from_slice(&0u32.to_le_bytes());
    write_cstr(&mut header, &project.pkg_name, 64);
    write_cstr(&mut header, &project.name, 64);
    assert_eq!(header.len(), 0xa8);

    // 4. 拼接并写入文件
    let mut final_bin = Vec::with_capacity(header.len() + theme_headers_section.len() + index_section.len() + s0_section.len() + blob_section.len());
    final_bin.extend_from_slice(&header);
    final_bin.extend_from_slice(&theme_headers_section);
    final_bin.extend_from_slice(&index_section);
    final_bin.extend_from_slice(&s0_section);
    final_bin.extend_from_slice(&blob_section);

    if let Some(parent) = out_bin.parent() {
        fs::create_dir_all(parent).map_err(|e| format!("create_dir_all: {}", e))?;
    }
    fs::write(out_bin, &final_bin).map_err(|e| format!("write {:?}: {}", out_bin, e))?;
    Ok(final_bin.len())
}

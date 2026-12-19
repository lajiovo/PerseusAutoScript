use color_quant::NeuQuant;
use std::collections::HashMap;
use std::fs::File;
use std::io::{BufReader, BufWriter};
use std::path::Path;

pub const RLE_MAGIC: u32 = 0x5AA5_21E0;

/// 解码 0x5AA521E0 压缩块 -> (palette_1024_bgra, pixel_indices)
pub fn decode_rle(data: &[u8], expected_w: u16, expected_h: u16) -> Result<(Vec<u8>, Vec<u8>), String> {
    if data.len() < 8 {
        return Err("RLE data too short".into());
    }
    let magic = u32::from_le_bytes([data[0], data[1], data[2], data[3]]);
    if magic != RLE_MAGIC {
        return Err(format!("Invalid RLE magic: 0x{:08x}", magic));
    }
    let h1 = u32::from_le_bytes([data[4], data[5], data[6], data[7]]);
    let unit_size = (h1 & 0x0f) as usize;
    let raw_len = (h1 >> 4) as usize;
    if unit_size == 0 {
        return Err("Invalid RLE unit_size 0".into());
    }

    let mut out = Vec::with_capacity(raw_len);
    let mut p = 8usize;
    while p < data.len() {
        let ctrl = data[p];
        p += 1;
        if (ctrl & 0x80) != 0 {
            let cnt = ((ctrl & 0x7f) as usize) * unit_size;
            if p + cnt > data.len() {
                return Err(format!("RLE literal overflow at {}", p));
            }
            out.extend_from_slice(&data[p..p + cnt]);
            p += cnt;
        } else {
            let cnt = (ctrl as usize) * unit_size;
            if p + unit_size > data.len() {
                return Err(format!("RLE run overflow at {}", p));
            }
            let unit = &data[p..p + unit_size];
            p += unit_size;
            for _ in 0..(ctrl as usize) {
                out.extend_from_slice(unit);
            }
        }
    }

    let pixel_count = (expected_w as usize) * (expected_h as usize);
    if out.len() != 1024 + pixel_count {
        return Err(format!(
            "RLE decoded len {} != expected {} (1024 + {}x{})",
            out.len(),
            1024 + pixel_count,
            expected_w,
            expected_h
        ));
    }

    let palette = out[..1024].to_vec();
    let indices = out[1024..].to_vec();
    Ok((palette, indices))
}

/// 将 indexed8 (palette_1024_bgra + pixel_indices) 转换为 RGBA8 像素数组
pub fn indexed8_to_rgba(palette: &[u8], indices: &[u8]) -> Vec<u8> {
    let mut rgba = Vec::with_capacity(indices.len() * 4);
    for &idx in indices {
        let base = (idx as usize) * 4;
        // 调色板存储顺序为 BGRA (经实测验证: [00, 00, 00, 00], [ff, ff, ff, alpha], ...)
        let b = palette[base];
        let g = palette[base + 1];
        let r = palette[base + 2];
        let a = palette[base + 3];
        rgba.push(r);
        rgba.push(g);
        rgba.push(b);
        rgba.push(a);
    }
    rgba
}

/// 将 RGBA8 像素保存为 PNG 文件
pub fn save_rgba_png(path: &Path, w: u16, h: u16, rgba: &[u8]) -> Result<(), String> {
    if let Some(parent) = path.parent() {
        std::fs::create_dir_all(parent).map_err(|e| format!("create_dir_all failed: {}", e))?;
    }
    let file = File::create(path).map_err(|e| format!("create png {:?} failed: {}", path, e))?;
    let mut encoder = png::Encoder::new(BufWriter::new(file), w as u32, h as u32);
    encoder.set_color(png::ColorType::Rgba);
    encoder.set_depth(png::BitDepth::Eight);
    let mut writer = encoder.write_header().map_err(|e| format!("png header error: {}", e))?;
    writer.write_image_data(rgba).map_err(|e| format!("png write error: {}", e))?;
    Ok(())
}

/// 读取 PNG 文件并统一转换为 RGBA8 -> (w, h, rgba)
pub fn load_png_rgba(path: &Path) -> Result<(u16, u16, Vec<u8>), String> {
    let file = File::open(path).map_err(|e| format!("open png {:?} failed: {}", path, e))?;
    let mut decoder = png::Decoder::new(BufReader::new(file));
    decoder.set_transformations(png::Transformations::EXPAND | png::Transformations::STRIP_16);
    let mut reader = decoder.read_info().map_err(|e| format!("read png info {:?}: {}", path, e))?;
    let mut buf = vec![0; reader.output_buffer_size()];
    let info = reader.next_frame(&mut buf).map_err(|e| format!("decode png {:?}: {}", path, e))?;
    let bytes = &buf[..info.buffer_size()];
    let w = info.width as u16;
    let h = info.height as u16;
    let rgba = match info.color_type {
        png::ColorType::Rgba => bytes.to_vec(),
        png::ColorType::Rgb => {
            let mut out = Vec::with_capacity((w as usize) * (h as usize) * 4);
            for chunk in bytes.chunks_exact(3) {
                out.extend_from_slice(&[chunk[0], chunk[1], chunk[2], 255]);
            }
            out
        }
        png::ColorType::GrayscaleAlpha => {
            let mut out = Vec::with_capacity((w as usize) * (h as usize) * 4);
            for chunk in bytes.chunks_exact(2) {
                out.extend_from_slice(&[chunk[0], chunk[0], chunk[0], chunk[1]]);
            }
            out
        }
        png::ColorType::Grayscale => {
            let mut out = Vec::with_capacity((w as usize) * (h as usize) * 4);
            for &g in bytes {
                out.extend_from_slice(&[g, g, g, 255]);
            }
            out
        }
        other => return Err(format!("Unsupported PNG color type: {:?}", other)),
    };
    Ok((w, h, rgba))
}

/// 将 RGBA8 图像量化为 indexed8 (1024B BGRA palette + w*h indices)
/// 若图像唯一颜色 <= 256，则精确无损构建调色板；否则使用 NeuQuant 量化（始终保留 index 0 为透明色）。
pub fn rgba_to_indexed8(rgba: &[u8]) -> (Vec<u8>, Vec<u8>) {
    let pixel_count = rgba.len() / 4;
    let mut exact_map: HashMap<[u8; 4], u8> = HashMap::new();
    let mut exact_list: Vec<[u8; 4]> = Vec::with_capacity(256);
    // index 0 固定为完全透明 [0,0,0,0]
    exact_map.insert([0, 0, 0, 0], 0);
    exact_list.push([0, 0, 0, 0]);

    let mut overflow = false;
    for px in rgba.chunks_exact(4) {
        let key = if px[3] == 0 {
            [0, 0, 0, 0]
        } else {
            [px[0], px[1], px[2], px[3]]
        };
        if !exact_map.contains_key(&key) {
            if exact_list.len() >= 256 {
                overflow = true;
                break;
            }
            let idx = exact_list.len() as u8;
            exact_map.insert(key, idx);
            exact_list.push(key);
        }
    }

    let mut palette = vec![0u8; 1024];
    let mut indices = Vec::with_capacity(pixel_count);

    if !overflow {
        for (i, c) in exact_list.iter().enumerate() {
            // 转为 BGRA
            palette[i * 4] = c[2];
            palette[i * 4 + 1] = c[1];
            palette[i * 4 + 2] = c[0];
            palette[i * 4 + 3] = c[3];
        }
        for px in rgba.chunks_exact(4) {
            let key = if px[3] == 0 {
                [0, 0, 0, 0]
            } else {
                [px[0], px[1], px[2], px[3]]
            };
            indices.push(*exact_map.get(&key).unwrap_or(&0));
        }
        return (palette, indices);
    }

    // 超过 256 色：使用 NeuQuant 量化为 255 色，保留 index 0 为透明
    let mut non_transparent = Vec::new();
    for px in rgba.chunks_exact(4) {
        if px[3] > 0 {
            non_transparent.extend_from_slice(px);
        }
    }
    if non_transparent.is_empty() {
        return (palette, vec![0u8; pixel_count]);
    }

    let nq = NeuQuant::new(10, 255, &non_transparent);
    let nq_pal = nq.color_map_rgba(); // 255 * 4 bytes RGBA
    for i in 0..255 {
        let dst = (i + 1) * 4;
        palette[dst] = nq_pal[i * 4 + 2];     // B
        palette[dst + 1] = nq_pal[i * 4 + 1]; // G
        palette[dst + 2] = nq_pal[i * 4];     // R
        palette[dst + 3] = nq_pal[i * 4 + 3]; // A
    }
    for px in rgba.chunks_exact(4) {
        if px[3] == 0 {
            indices.push(0);
        } else {
            let idx = (nq.index_of(px) as u8).saturating_add(1);
            indices.push(idx);
        }
    }
    (palette, indices)
}

/// 标准 1-byte RLE 编码 -> 0x5AA521E0 压缩块
pub fn encode_rle(palette: &[u8], indices: &[u8]) -> Vec<u8> {
    let raw_len = palette.len() + indices.len();
    let mut raw = Vec::with_capacity(raw_len);
    raw.extend_from_slice(palette);
    raw.extend_from_slice(indices);

    let mut out = Vec::with_capacity(raw_len / 2 + 16);
    out.extend_from_slice(&RLE_MAGIC.to_le_bytes());
    let h1 = ((raw_len as u32) << 4) | 1u32;
    out.extend_from_slice(&h1.to_le_bytes());

    let n = raw.len();
    let mut i = 0usize;
    while i < n {
        // 检查连续相同字节长度
        let mut run = 1usize;
        while i + run < n && run < 127 && raw[i + run] == raw[i] {
            run += 1;
        }
        if run >= 3 {
            out.push(run as u8); // bit7 = 0 -> repeat
            out.push(raw[i]);
            i += run;
        } else {
            // 收集 literal，直到遇到 >=3 连续重复或达到 127
            let lit_start = i;
            let mut lit_len = 0usize;
            while i < n && lit_len < 127 {
                if i + 2 < n && raw[i] == raw[i + 1] && raw[i] == raw[i + 2] {
                    break;
                }
                i += 1;
                lit_len += 1;
            }
            if lit_len == 0 {
                // 边界兜底
                out.push(0x81);
                out.push(raw[i]);
                i += 1;
            } else {
                out.push(0x80 | (lit_len as u8));
                out.extend_from_slice(&raw[lit_start..lit_start + lit_len]);
            }
        }
    }
    out
}

/// 将 PNG 文件编码为 RLE 压缩块 -> (w, h, rle_bytes)
pub fn encode_png_to_rle(path: &Path) -> Result<(u16, u16, Vec<u8>), String> {
    let (w, h, rgba) = load_png_rgba(path)?;
    let (palette, indices) = rgba_to_indexed8(&rgba);
    let rle = encode_rle(&palette, &indices);
    Ok((w, h, rle))
}

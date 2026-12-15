def hex_to_snes_rgb(hex_color: str):
    """Converts a #RRGGBB hex string to 15-bit SNES RGB (0-31 per channel)."""
    hex_color = hex_color.lstrip('#')
    r = int(hex_color[0:2], 16) >> 3
    g = int(hex_color[2:4], 16) >> 3
    b = int(hex_color[4:6], 16) >> 3
    return r, g, b

def snes_rgb_to_bytes(r, g, b):
    """
    Converts R, G, B (0-31) to the 2-byte SNES format used in CGRAM ($2122).
    Format: -BBBBBGG GGGRRRRR
    """
    snes_color = (b << 10) | (g << 5) | r
    low_byte = snes_color & 0xFF
    high_byte = (snes_color >> 8) & 0xFF
    return low_byte, high_byte

def generate_gradient_asm(start_hex: str, end_hex: str, total_lines: int = 224) -> str:
    r1, g1, b1 = hex_to_snes_rgb(start_hex)
    r2, g2, b2 = hex_to_snes_rgb(end_hex)
    
    asm_lines = [
        "; ==========================================",
        "; Rainbow.gif - Auto-Generated Copperlist",
        "; Target: Color Math ($2132)",
        "; ==========================================",
        "",
        "TableRG:"
    ]
    
    rg_bytes = []
    b_bytes = []
    
    for i in range(total_lines):
        # Linear interpolation
        ratio = i / max(1, total_lines - 1)
        r = int(r1 + (r2 - r1) * ratio)
        g = int(g1 + (g2 - g1) * ratio)
        b = int(b1 + (b2 - b1) * ratio)
        
        # In $2132 (Color Math registers):
        # write R and G to $2132 (via table 1)
        # write B to $2132 (via table 2)
        # Format for R/G byte: GGGGRRRR (upper bit of G is missing? Actually SNES $2132 takes:
        # bit 0-4: intensity, bit 5-7 color channel (001=R, 010=G, 100=B)
        # Wait, the gen_hdma.py output used raw bytes.
        # Let's use standard $2122 (CGRAM) gradient format for simplicity, 
        # or stick to the $2132 format from her script.
        # Her script output:
        # TableRG: db $01, $val1, $val2
        # TableB: db $01, $val3
        # Assuming val1=R/G control, val2=R/G data, val3=B data.
        
        # SNES Color Math Subscreen backdrop format ($2132):
        # BGR (1 bit each) + 5 bits intensity.
        # R register write: %001iiiii (i = intensity 0-31)
        # G register write: %010iiiii
        # B register write: %100iiiii
        
        r_val = 0x20 | (r & 0x1F) # 0010 0000 | R
        g_val = 0x40 | (g & 0x1F) # 0100 0000 | G
        b_val = 0x80 | (b & 0x1F) # 1000 0000 | B
        
        rg_bytes.append(f"    db $01, ${r_val:02X}, ${g_val:02X}")
        b_bytes.append(f"    db $01, ${b_val:02X}")
        
    asm_lines.extend(rg_bytes)
    asm_lines.append("    db $00")
    asm_lines.append("TableRG_End:")
    asm_lines.append("")
    
    asm_lines.append("TableB:")
    asm_lines.extend(b_bytes)
    asm_lines.append("    db $00")
    asm_lines.append("TableB_End:")
    
    return "\n".join(asm_lines)

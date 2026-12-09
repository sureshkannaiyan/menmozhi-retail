const NAMED_SWATCHES={
 black:'#171b24',white:'#ffffff',red:'#dc2626',blue:'#2563eb',navy:'#172554',
 navyblue:'#172554',maroon:'#800000',winered:'#722f37',burgundy:'#800020',
 green:'#16834a',olive:'#65751c',emerald:'#059669',gold:'#d4a017',
 yellow:'#eab308',pink:'#ec4899',rose:'#e88a9a',rosegold:'#b76e79',
 purple:'#7e22ce',violet:'#7c3aed',silver:'#c0c0c0',grey:'#808080',
 gray:'#808080',brown:'#8b5e3c',beige:'#d6c5a1',cream:'#fff3d6',
 orange:'#f97316',teal:'#0f766e',cyan:'#06b6d4'
};

export function colourSwatchValue(value){
 const raw=String(value||'').trim();
 if(/^#[0-9a-f]{3,8}$/i.test(raw)||/^(rgb|hsl)a?\(/i.test(raw))return raw;
 return NAMED_SWATCHES[raw.toLowerCase().replace(/[^a-z]/g,'')]||'#9aaec8';
}

# Textures

- Vanilla formats: _d BC1 (BC3 with alpha), _n BC5, _s BC5, _g BC1, _msn BC3/BC1, _e BC1 or BGRA [fact:texture.roles]
- Vanilla uses UNORM formats, power-of-two sizes and full mip chains [fact:texture.roles]
- BC7 loads in every role and keeps gradients that BC1/BC3 band; it costs BC3's size, twice BC1 [fact:texture.bc7]
- Size limit is Direct3D 11's 16384 px; 4K is common in mods, 8K works; `tex inspect` prints vram_mb [fact:texture.size_limit]
- Convert: `f4forge tex convert <png> --role diffuse` (mips generated; `--format BC7_UNORM`) [fact:texture.roles]
- Inspect: `f4forge tex inspect <dds>` warns on format and mips [fact:texture.roles]
- Texture paths in materials and NIFs are relative to Data/Textures [fact:mesh.nif_header]
- Pack big texture sets into <Plugin> - Textures.ba2 (DX10) [fact:ba2.dx10_chunks]

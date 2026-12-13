import struct, sys
sys.path.insert(0, '/tmp/cr/dm/tools')
from capstone import Cs, CS_ARCH_ARM64, CS_MODE_ARM

# sdk-shaped: image 0xb844e8, text_end 0x664000, m0 0x66301c, dyn 0x50532c -> table at 0xb68348
img = bytearray(0xb844e8)
struct.pack_into('<I', img, 0, 0x14000008)
struct.pack_into('<I', img, 4, 0x66301c)
img[0x66301c:0x663020] = b'MOD0'
struct.pack_into('<6i', img, 0x663020, 0x50532c, 0x521fe4, 0x5f050c, 0x3ad6b8, 0x3ed304, 0x521fec)
struct.pack_into('<QQ', img, 0xb68348, 0xe, 0x170839)
struct.pack_into('<QQ', img, 0xb68358, 0, 0)
for a in range(0x80, 0x66301c, 4):
    struct.pack_into('<I', img, a, 0xD503201F)   # nop = decodable code
md = Cs(CS_ARCH_ARM64, CS_MODE_ARM)
import nso_code
# nso_code in /tmp/cr is CLEAN (no overlay) - apply the overlay first? /tmp/cr was re-cloned clean.
# Instead run the overlay's patch application:
sys.path.insert(0, '/home/user/nxnative-pocket-builder-v2/tools')
from pathlib import Path
import classic_pin_overlay as o
print('overlay:', o.restore_rewriter_header_guard(Path('/tmp/cr')))
out = nso_code.data_blocks(img, 0x664000, md)
print('data_blocks:', [(hex(s), hex(e)) for s, e in out])

import mmap, struct

m = mmap.mmap(-1, 32, 'MAHMSharedMemory')
sig, ver, hsize, n, esize = struct.unpack_from('<4sIIII', m, 0)
m.close()

m = mmap.mmap(-1, hsize + n * esize, 'MAHMSharedMemory')
for i in range(n):
    off = hsize + i * esize
    nome = m[off:off + 260].split(b'\0')[0].decode('latin-1')
    unidade = m[off + 260:off + 520].split(b'\0')[0].decode('latin-1')
    valor = struct.unpack_from('<f', m, off + 1300)[0]
    print(f'{i:2d}  {nome:32s} {valor:10.1f} {unidade}')
m.close()
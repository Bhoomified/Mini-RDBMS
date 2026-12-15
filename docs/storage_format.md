# Storage format

All integers use big-endian byte order. Physical pages are 4096 bytes. Page 0 contains MRDP, version 1, an unsigned 64-bit payload length and the SHA-256 digest of that payload. The remaining physical pages hold the padded payload. Its MRDB version 2 stream contains table and column metadata, heap images, RID mappings and index definitions. Index nodes are reconstructed when opening. A logical heap page may span two physical pages because metadata precedes it.

Each MRPG heap image begins with a 16-byte header (>4sIHHI) for magic, page ID, slot count, free start and free end. Each four-byte directory entry holds a 16-bit offset and length. A zero length means deleted. The compact record area grows backwards. An external >QII mapping stores RID, heap page and slot. Updates can relocate a record while preserving its RID. Slots are reusable. The inspector decodes the same serialized heap images used for persistence.

The row starts with one NULL bitmap bit per column rounded up to whole bytes. Non-NULL fields follow schema order. INT uses signed 64 bits, FLOAT an IEEE double, BOOL one byte, TEXT a 32-bit length and UTF-8 bytes. Column addition rewrites into a replacement heap before swapping it into the catalog.

WAL headers use >4sQBIQI for MRWL, transaction ID, kind, page ID, byte count and CRC32 of payload. BEGIN starts a fresh sequence. PAGE_IMAGE carries the complete physical page. COMMIT seals pending images. An incomplete tail is ignored, a checksum mismatch stops recovery. A complete committed image is validated in a temporary file before replacement. A synced checkpoint permits clearing the WAL. The WAL API shows current log bytes and the last append sequence observed by the running handle. Historical log entries do not survive a checkpoint and restart.

An I/O failure after WAL COMMIT can leave a committed change recoverable even when the caller receives an error. Reopen and check state before retrying. Never discard the WAL manually.

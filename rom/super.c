// SPDX-License-Identifier: MIT
/*
 * pdx256-super: the part of the LineageOS zip that a recovery's shell cannot do.
 *
 *   pdx256-super list                                  the partitions in "super"
 *   pdx256-super open   SLOT NAME ...                  map these partitions if they are not mapped
 *   pdx256-super fit    SLOT NAME=BYTES ...            do these sizes fit? Reads only
 *   pdx256-super resize SLOT NAME=BYTES ...            set them and map the partitions again
 *   pdx256-super hash   TARGET BYTES                   SHA-256 of the first BYTES
 *   pdx256-super write  TARGET BYTES SHA256 ZIP ENTRY  unpack an entry, compare it, write it, read it back
 *
 * "super" holds the logical partitions of both slots, and a table in it says which sectors
 * belong to which partition. The format and the rules for a valid table are Android's:
 * metadata_format.h and reader.cpp in system/core/fs_mgr/liblp. There is one table per slot and
 * a spare one, each with a backup. Android's own fastboot mode writes a change into the tables of
 * both slots, this program writes it into all of them: first the backups, then the first copies,
 * so that one valid copy exists at any time. Where the first copy is damaged, the backup is the
 * valid one and comes last.
 *
 * A finished update of the phone leaves its own partitions in the table, in a group named
 * "cow". Android drops them when the next update comes, and so does this program. Whether an
 * update is still waiting is for the caller to find out: /metadata/ota/snapshots has files then.
 *
 * An image of up to 256 MiB is unpacked into memory and compared before its partition changes.
 * A recovery starts with boot, init_boot, vendor_boot and dtbo of its slot, and a damaged zip or
 * a loose cable must not leave one of these half written. The larger images are parts of Android
 * in "super", which no recovery needs. They are compared while they are written.
 *
 * A name is given without its slot. -s FILE in front works on a file in place of the phone's
 * "super" and maps nothing. The tests use that.
 *
 * Build: see build.sh. Any C library will do, and of zlib only the reading half is used.
 */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <linux/dm-ioctl.h>
#include <linux/fs.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/stat.h>
#include <sys/sysmacros.h>
#include <unistd.h>
#include <zlib.h>

#define SECTOR 512u
#define BLOCK 4096u
#define ALIGN 2048u		/* sectors, 1 MiB: where Android starts a partition */
#define CHUNK (4u << 20)
#define WHOLE (256u << 20)	/* the largest image that is compared before it is written */
#define GEOMETRY_MAGIC 0x616c4467u
#define HEADER_MAGIC 0x414c5030u
#define ATTR_UPDATED 4u		/* the content came with an update. Not true any more afterwards */
#define LEFTOVERS "cow"
#define NAME 36
#ifndef SOURCE			/* build.sh gives the SHA-256 of this file */
#define SOURCE "not known"
#endif

/* What to do next, where the reason alone does not tell. The installer prints these texts on the phone. */
#define NEW_TABLE ". Flash Sony's firmware from a PC, then install the zip again"
#define NEW_ZIP ". If this happens twice, download the zip again and compare its SHA-256 with the one on the download page"

static void stop(const char *text, ...) __attribute__((noreturn, format(printf, 1, 2)));
static void stop(const char *text, ...)
{
	va_list args;

	fflush(stdout);
	fputs("STOP: ", stderr);
	va_start(args, text);
	vfprintf(stderr, text, args);
	va_end(args);
	fputc('\n', stderr);
	exit(1);
}
#define need(ok, ...) do { if (!(ok)) stop(__VA_ARGS__); } while (0)

static void *get(size_t bytes)
{
	void *p = NULL;

	need(!posix_memalign(&p, BLOCK, bytes ? bytes : 1), "not enough memory is free");
	return memset(p, 0, bytes);
}

/* ---- SHA-256 ------------------------------------------------------------------------ */

static const uint32_t K[64] = {
	0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
	0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
	0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
	0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
	0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
	0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
	0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
	0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2,
};

struct sha {
	uint32_t h[8];
	uint64_t bytes;
	uint8_t rest[64];
};

#ifdef __ARM_FEATURE_SHA2
#include <arm_neon.h>
static void sha_blocks(uint32_t h[8], const uint8_t *p, size_t blocks)
{
	uint32x4_t a = vld1q_u32(h), e = vld1q_u32(h + 4);

	for (; blocks; blocks--, p += 64) {
		uint32x4_t a0 = a, e0 = e, w[4], m, before;

		for (int i = 0; i < 4; i++)
			w[i] = vreinterpretq_u32_u8(vrev32q_u8(vld1q_u8(p + 16 * i)));
		for (int i = 0; i < 64; i += 4) {
			m = w[i / 4 % 4];
			if (i >= 16) {
				m = vsha256su1q_u32(vsha256su0q_u32(w[0], w[1]), w[2], w[3]);
				w[0] = w[1];
				w[1] = w[2];
				w[2] = w[3];
				w[3] = m;
			}
			m = vaddq_u32(m, vld1q_u32(K + i));
			before = a;
			a = vsha256hq_u32(a, e, m);
			e = vsha256h2q_u32(e, before, m);
		}
		a = vaddq_u32(a, a0);
		e = vaddq_u32(e, e0);
	}
	vst1q_u32(h, a);
	vst1q_u32(h + 4, e);
}
#else
#define ROR(x, n) ((x) >> (n) | (x) << (32 - (n)))
static void sha_blocks(uint32_t h[8], const uint8_t *p, size_t blocks)
{
	for (; blocks; blocks--, p += 64) {
		uint32_t w[64], s[8];

		for (int i = 0; i < 16; i++)
			w[i] = (uint32_t)p[4 * i] << 24 | p[4 * i + 1] << 16 | p[4 * i + 2] << 8 | p[4 * i + 3];
		for (int i = 16; i < 64; i++)
			w[i] = w[i - 16] + w[i - 7] +
			       (ROR(w[i - 15], 7) ^ ROR(w[i - 15], 18) ^ w[i - 15] >> 3) +
			       (ROR(w[i - 2], 17) ^ ROR(w[i - 2], 19) ^ w[i - 2] >> 10);
		memcpy(s, h, sizeof(s));
		for (int i = 0; i < 64; i++) {
			uint32_t one = s[7] + (ROR(s[4], 6) ^ ROR(s[4], 11) ^ ROR(s[4], 25)) +
				       ((s[4] & s[5]) ^ (~s[4] & s[6])) + K[i] + w[i];
			uint32_t two = (ROR(s[0], 2) ^ ROR(s[0], 13) ^ ROR(s[0], 22)) +
				       ((s[0] & s[1]) ^ (s[0] & s[2]) ^ (s[1] & s[2]));

			memmove(s + 1, s, 7 * sizeof(*s));
			s[4] += one;
			s[0] = one + two;
		}
		for (int i = 0; i < 8; i++)
			h[i] += s[i];
	}
}
#endif

static void sha_start(struct sha *s)
{
	static const uint32_t first[8] = {
		0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a, 0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19,
	};

	memcpy(s->h, first, sizeof(first));
	s->bytes = 0;
}

static void sha_add(struct sha *s, const void *data, size_t bytes)
{
	const uint8_t *p = data;
	size_t have = s->bytes % 64;

	s->bytes += bytes;
	if (have) {
		size_t n = bytes < 64 - have ? bytes : 64 - have;

		memcpy(s->rest + have, p, n);
		p += n;
		bytes -= n;
		if (have + n < 64)
			return;
		sha_blocks(s->h, s->rest, 1);
	}
	sha_blocks(s->h, p, bytes / 64);
	memcpy(s->rest, p + bytes / 64 * 64, bytes % 64);
}

static void sha_end(struct sha *s, uint8_t out[32])
{
	uint64_t bits = s->bytes * 8;
	uint8_t tail[72] = { 0x80 };
	size_t pad = 1 + (119 - s->bytes % 64) % 64;

	for (int i = 0; i < 8; i++)
		tail[pad + i] = bits >> (56 - 8 * i);
	sha_add(s, tail, pad + 8);
	for (int i = 0; i < 32; i++)
		out[i] = s->h[i / 4] >> (24 - i % 4 * 8);
}

static void sha256(const void *data, size_t bytes, uint8_t out[32])
{
	struct sha s;

	sha_start(&s);
	sha_add(&s, data, bytes);
	sha_end(&s, out);
}

static const char *hex(const uint8_t sum[32])
{
	static char text[65];

	for (int i = 0; i < 32; i++)
		sprintf(text + 2 * i, "%02x", sum[i]);
	return text;
}

/* ---- files and devices --------------------------------------------------------------- */

/* With ADB sideload the zip stays on the PC, and every read of it goes through the cable. */
static const char *cable(const char *path)
{
	return strncmp(path, "/sideload/", 10) ? "" : ". Check the cable to the PC";
}

static void take(int fd, void *data, size_t bytes, uint64_t at, const char *what)
{
	for (size_t done = 0; done < bytes;) {
		ssize_t n = pread(fd, (char *)data + done, bytes - done, at + done);

		need(n > 0 || (n < 0 && errno == EINTR), "cannot read %s: %s%s", what, n ? strerror(errno) : "it is too short", cable(what));
		done += n > 0 ? n : 0;
	}
}

static void put(int fd, const void *data, size_t bytes, uint64_t at, const char *what)
{
	for (size_t done = 0; done < bytes;) {
		ssize_t n = pwrite(fd, (const char *)data + done, bytes - done, at + done);

		need(n > 0 || (n < 0 && errno == EINTR), "cannot write %s: %s", what, n ? strerror(errno) : "it is full");
		done += n > 0 ? n : 0;
	}
}

/* Size in bytes. Sets *device to the number of a block device and to 0 for a file. */
static uint64_t size_of(int fd, dev_t *device, const char *what)
{
	struct stat st;
	uint64_t bytes;

	need(!fstat(fd, &st), "cannot look at %s: %s", what, strerror(errno));
	if (device)
		*device = 0;
	if (S_ISREG(st.st_mode))
		return st.st_size;
	need(S_ISBLK(st.st_mode) && !ioctl(fd, BLKGETSIZE64, &bytes), "%s is not a partition", what);
	if (device)
		*device = st.st_rdev;
	return bytes;
}

/* Onto the storage, and out of memory: what is read next comes from the storage. */
static void settle(int fd, dev_t device, const char *what)
{
	need(!fsync(fd), "cannot write %s: %s", what, strerror(errno));
	if (device)
		need(!ioctl(fd, BLKFLSBUF, 0), "cannot flush %s: %s", what, strerror(errno));
}

/* ---- the partition table ------------------------------------------------------------- */

struct __attribute__((packed)) geometry {
	uint32_t magic, bytes;
	uint8_t sum[32];
	uint32_t room, slots, block;
};

struct __attribute__((packed)) list {
	uint32_t offset, count, bytes;
};

struct __attribute__((packed)) header {
	uint32_t magic;
	uint16_t major, minor;
	uint32_t bytes;
	uint8_t sum[32];
	uint32_t tables_bytes;
	uint8_t tables_sum[32];
	struct list partitions, extents, groups, devices;
	uint32_t flags;			/* from version 10.2 on */
	uint8_t reserved[124];
};
#define OLD_HEADER 128u

struct __attribute__((packed)) partition {
	char name[NAME];
	uint32_t attributes, first, extents, group;
};

struct __attribute__((packed)) extent {
	uint64_t sectors;
	uint32_t type;			/* 0: these sectors of the device, 1: zeros */
	uint64_t start;
	uint32_t device;
};

struct __attribute__((packed)) group {
	char name[NAME];
	uint32_t flags;
	uint64_t limit;
};

struct __attribute__((packed)) device {
	uint64_t first;
	uint32_t alignment, alignment_offset;
	uint64_t bytes;
	char name[NAME];
	uint32_t flags;
};

_Static_assert(sizeof(struct geometry) == 52 && sizeof(struct header) == 256 && sizeof(struct partition) == 52 &&
	       sizeof(struct extent) == 24 && sizeof(struct group) == 48 && sizeof(struct device) == 64, "layout");

struct table {
	int sound;			/* its checksums are right */
	struct header head;
	struct partition *part;
	struct extent *extent;
	struct group *group;
	struct device device;
};

struct disk {
	const char *path;
	int fd;
	dev_t device;
	uint64_t bytes;
	struct geometry geometry;
};

static int known_name(const char *name)
{
	size_t n = strnlen(name, NAME);

	return n && n < NAME && strspn(name, "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-") == n;
}

static uint64_t place(const struct disk *d, unsigned slot, int backup)
{
	return 3 * BLOCK + (uint64_t)d->geometry.room * (slot + (backup ? d->geometry.slots : 0));
}

/* Android's rules, and on top of them what is true for this phone: everything is in "super",
 * and no name in the table waits for a slot. Returns what is wrong, or NULL. */
static const char *parse(const uint8_t *blob, const struct disk *d, struct table *t)
{
	struct header *h = &t->head;
	const uint8_t *body;
	uint8_t want[32], sum[32];

	memset(t, 0, sizeof(*t));
	memcpy(h, blob, OLD_HEADER);
	if (h->magic != HEADER_MAGIC)
		return "it is empty";
	if (h->major != 10 || h->minor > 2 || h->bytes != (h->minor < 2 ? OLD_HEADER : sizeof(*h)))
		return "its version is unknown";
	memcpy(h, blob, h->bytes);
	memcpy(want, h->sum, 32);
	memset(h->sum, 0, 32);
	sha256(h, h->bytes, sum);
	memcpy(h->sum, want, 32);
	if (memcmp(sum, want, 32))
		return "its header is damaged";
	if (h->tables_bytes > d->geometry.room - h->bytes)
		return "it is too long";
	body = blob + h->bytes;
	sha256(body, h->tables_bytes, sum);
	if (memcmp(sum, h->tables_sum, 32))
		return "it is damaged";
	t->sound = 1;

	const struct { struct list *l; uint32_t bytes; } lists[4] = {
		{ &h->partitions, sizeof(*t->part) }, { &h->extents, sizeof(*t->extent) },
		{ &h->groups, sizeof(*t->group) }, { &h->devices, sizeof(t->device) },
	};
	for (int i = 0; i < 4; i++)
		if (lists[i].l->bytes != lists[i].bytes || lists[i].l->offset > h->tables_bytes ||
		    (uint64_t)lists[i].l->count * lists[i].bytes > h->tables_bytes - lists[i].l->offset)
			return "it has an unknown layout";
	if (h->devices.count != 1)
		return "it uses more than one device";
	t->part = memcpy(get(h->partitions.count * sizeof(*t->part)), body + h->partitions.offset, h->partitions.count * sizeof(*t->part));
	t->extent = memcpy(get(h->extents.count * sizeof(*t->extent)), body + h->extents.offset, h->extents.count * sizeof(*t->extent));
	t->group = memcpy(get(h->groups.count * sizeof(*t->group)), body + h->groups.offset, h->groups.count * sizeof(*t->group));
	memcpy(&t->device, body + h->devices.offset, sizeof(t->device));

	if (strncmp(t->device.name, "super", NAME) || t->device.flags || t->device.bytes != d->bytes ||
	    t->device.first > d->bytes / SECTOR || t->device.first * SECTOR < place(d, d->geometry.slots, 1))
		return "it does not belong to this phone's super";
	for (uint32_t i = 0; i < h->groups.count; i++) {
		if (t->group[i].flags || !known_name(t->group[i].name))
			return "it has a group of an unknown kind";
		for (uint32_t j = 0; j < i; j++)
			if (!strcmp(t->group[i].name, t->group[j].name))
				return "it has a group twice";
	}
	for (uint32_t i = 0; i < h->partitions.count; i++) {
		const struct partition *p = &t->part[i];

		if ((p->attributes & ~(h->minor ? 13u : 1u)) || !known_name(p->name) || p->group >= h->groups.count ||
		    p->first > h->extents.count || p->extents > h->extents.count - p->first)
			return "it has a partition of an unknown kind";
		for (uint32_t j = 0; j < i; j++)
			if (!strcmp(p->name, t->part[j].name))
				return "it has a partition twice";
	}
	for (uint32_t i = 0; i < h->extents.count; i++) {
		const struct extent *e = &t->extent[i];

		if (e->type > 1 || !e->sectors || e->sectors > d->bytes / SECTOR || (!e->type && (e->device || e->start < t->device.first ||
		    e->start > d->bytes / SECTOR - e->sectors)))
			return "it points outside of super";
	}
	return NULL;
}

static void open_disk(struct disk *d, const char *path, int write)
{
	uint8_t block[BLOCK], sum[32], want[32];

	d->path = path;
	d->fd = open(path, (write ? O_RDWR : O_RDONLY) | O_CLOEXEC);
	need(d->fd >= 0, "cannot open %s: %s", path, strerror(errno));
	d->bytes = size_of(d->fd, &d->device, path);
	for (int copy = 1; copy <= 2; copy++) {
		struct geometry *g = &d->geometry;

		take(d->fd, block, BLOCK, copy * BLOCK, path);
		memcpy(g, block, sizeof(*g));
		memcpy(want, g->sum, 32);
		memset(g->sum, 0, 32);
		sha256(g, sizeof(*g), sum);
		if (g->magic == GEOMETRY_MAGIC && g->bytes == sizeof(*g) && !memcmp(sum, want, 32)) {
			need(g->room >= BLOCK && g->room <= 1u << 20 && g->room % SECTOR == 0 && g->slots >= 2 && g->slots <= 4 && g->block == BLOCK,
			     "super has a form this installer does not know" NEW_TABLE);
			return;
		}
	}
	stop("%s holds no partition table" NEW_TABLE, path);
}

/* The table that Android would use for this slot: the backup only where the first copy is damaged.
 * A first copy that is whole but of an unknown kind can be newer than its backup, so it is a reason to stop. */
static void load(const struct disk *d, unsigned slot, struct table *t)
{
	uint8_t *blob = get(d->geometry.room);
	const char *wrong = NULL;

	for (int backup = 0; backup < 2; backup++) {
		take(d->fd, blob, d->geometry.room, place(d, slot, backup), d->path);
		wrong = parse(blob, d, t);
		if (!wrong)
			break;
		printf("%s table of slot %c: %s\n", backup ? "backup" : "first", 'a' + slot, wrong);
		if (t->sound)
			break;
	}
	need(!wrong, "slot %c has no usable partition table: %s" NEW_TABLE, 'a' + slot, wrong);
	free(blob);
}

static uint64_t sectors_of(const struct table *t, const struct partition *p)
{
	uint64_t sum = 0;

	for (uint32_t i = 0; i < p->extents; i++)
		sum += t->extent[p->first + i].sectors;
	return sum;
}

/* The table with its checksums, as it goes onto the storage. */
static uint8_t *pack(const struct disk *d, struct table *t, size_t *bytes)
{
	struct header *h = &t->head;
	struct { struct list *l; const void *data; } lists[4] = {
		{ &h->partitions, t->part }, { &h->extents, t->extent }, { &h->groups, t->group }, { &h->devices, &t->device },
	};
	uint8_t *blob = get(d->geometry.room);
	size_t at = 0;

	for (int i = 0; i < 4; i++) {
		size_t n = (size_t)lists[i].l->count * lists[i].l->bytes;

		need(n <= d->geometry.room - h->bytes - at, "the new partition table is too long" NEW_TABLE);
		lists[i].l->offset = at;
		memcpy(blob + h->bytes + at, lists[i].data, n);
		at += n;
	}
	h->tables_bytes = at;
	sha256(blob + h->bytes, at, h->tables_sum);
	memset(h->sum, 0, 32);
	memcpy(blob, h, h->bytes);
	sha256(blob, h->bytes, h->sum);
	memcpy(blob, h, h->bytes);
	*bytes = h->bytes + at;
	return blob;
}

/* ---- new sizes ------------------------------------------------------------------------ */

struct wish {
	char name[NAME + 1];
	uint64_t sectors;
	struct partition *old;
};

struct piece {
	uint64_t start, end;
};

static int by_start(const void *a, const void *b)
{
	const struct piece *x = a, *y = b;

	return x->start < y->start ? -1 : x->start > y->start;
}

/* What other partitions occupy, in order. Two of them in the same place is a damaged table. */
static struct piece *pieces(const struct table *t, uint32_t *count)
{
	struct piece *list = get(t->head.extents.count * sizeof(*list));
	uint32_t n = 0;

	for (uint32_t i = 0; i < t->head.partitions.count; i++)
		for (uint32_t j = 0; j < t->part[i].extents; j++) {
			const struct extent *e = &t->extent[t->part[i].first + j];

			if (e->type)
				continue;
			need(n < t->head.extents.count, "the partition table uses a sector range twice" NEW_TABLE);
			list[n++] = (struct piece){ e->start, e->start + e->sectors };
		}
	qsort(list, n, sizeof(*list), by_start);
	for (uint32_t i = 1; i < n; i++)
		need(list[i].start >= list[i - 1].end, "two partitions of the table overlap" NEW_TABLE);
	*count = n;
	return list;
}

static struct wish *find(struct wish *wishes, int count, const char *name)
{
	for (int i = 0; i < count; i++)
		if (!strcmp(wishes[i].name, name))
			return &wishes[i];
	return NULL;
}

static int leftover(const struct table *t, const struct partition *p)
{
	return !strcmp(t->group[p->group].name, LEFTOVERS);
}

/* What takes the room, if it belongs to neither slot: "scratch" of adb remount, for example. */
static void too_full(const struct table *t, uint64_t wanted, uint64_t room)
{
	for (uint32_t i = 0; i < t->head.partitions.count; i++) {
		const char *name = t->part[i].name, *slot = strrchr(name, '_');

		if (t->part[i].extents && !leftover(t, &t->part[i]) && (!slot || (strcmp(slot, "_a") && strcmp(slot, "_b"))))
			stop("super has too little room, and %" PRIu64 " MB of it belong to %s. If you do not need that: in the recovery "
			     "choose Reboot > Fastboot, then on the PC: fastboot delete-logical-partition %s. Then install the zip again",
			     sectors_of(t, &t->part[i]) * SECTOR / 1000000, name, name);
	}
	stop("super has too little room: %" PRIu64 " MB are needed and %" PRIu64 " MB are free beside the other slot" NEW_TABLE,
	     wanted * SECTOR / 1000000, room * SECTOR / 1000000);
}

/* A new table: the wished partitions get new places in the free room, all others keep theirs. */
static void plan(const struct disk *d, struct table *t, struct wish *wishes, int count, struct table *out)
{
	struct table rest = *t;
	uint64_t last = d->bytes / SECTOR, wanted = 0, room = 0;
	uint32_t used, most, n = 0, kept = 0;
	struct piece *busy;

	for (int i = 0; i < count; i++)
		wanted += (wishes[i].sectors + ALIGN - 1) / ALIGN * ALIGN;
	rest.part = memcpy(get(t->head.partitions.count * sizeof(*t->part)), t->part, t->head.partitions.count * sizeof(*t->part));
	for (uint32_t i = 0; i < t->head.partitions.count; i++) {
		struct wish *w = find(wishes, count, t->part[i].name);

		if (w)
			w->old = &t->part[i];
		if (w || leftover(t, &t->part[i]))
			rest.part[i].extents = 0;
	}
	for (int i = 0; i < count; i++)
		need(wishes[i].old, "the phone has no partition %s. In the recovery choose Reboot > Fastboot, then on the PC: "
		     "fastboot create-logical-partition %s 4096. Then install the zip again", wishes[i].name, wishes[i].name);
	busy = pieces(t, &used);		/* the whole old table has to make sense as well */
	free(busy);
	busy = pieces(&rest, &used);

	/* Each gap can end one partition and start the next one. */
	most = t->head.extents.count + used + 1 + count;
	*out = *t;
	out->part = get(t->head.partitions.count * sizeof(*out->part));
	out->extent = get(most * sizeof(*out->extent));

	uint32_t gap = 0;
	uint64_t from = t->device.first, left = 0;

#define NEXT_GAP() do { \
		uint64_t to = gap < used ? busy[gap].start : last; \
		from = (from + ALIGN - 1) / ALIGN * ALIGN; \
		left = to > from ? (to - from) / (BLOCK / SECTOR) * (BLOCK / SECTOR) : 0; \
		room += left; \
	} while (0)

	NEXT_GAP();
	for (uint32_t i = 0; i < t->head.partitions.count; i++) {
		struct partition *p = &out->part[kept];
		struct wish *w = find(wishes, count, t->part[i].name);
		uint32_t first = n;

		if (!w && leftover(t, &t->part[i]))
			continue;
		kept++;
		*p = t->part[i];
		if (!w) {
			for (uint32_t j = 0; j < t->part[i].extents; j++) {
				need(n < most, "the new partition table is too long");
				out->extent[n++] = t->extent[t->part[i].first + j];
			}
		} else {
			p->attributes &= ~ATTR_UPDATED;
			for (uint64_t open = w->sectors; open;) {
				uint64_t part = open < left ? open : left;

				if (part) {
					need(n < most, "the new partition table is too long");
					out->extent[n++] = (struct extent){ .sectors = part, .start = from };
					open -= part;
					from = (from + part + ALIGN - 1) / ALIGN * ALIGN;
					left = left > (part + ALIGN - 1) / ALIGN * ALIGN ? left - (part + ALIGN - 1) / ALIGN * ALIGN : 0;
				}
				if (!open)
					break;
				if (!left) {
					if (gap == used)
						too_full(t, wanted, room);
					from = busy[gap++].end;
					NEXT_GAP();
				}
			}
		}
		p->first = first;
		p->extents = n - first;
	}
#undef NEXT_GAP
	out->head.partitions.count = kept;
	out->head.extents.count = n;
	free(rest.part);
	free(busy);

	for (uint32_t i = 0; i < out->head.groups.count; i++) {
		uint64_t sum = 0;

		for (uint32_t j = 0; j < out->head.partitions.count; j++)
			if (out->part[j].group == i)
				sum += sectors_of(out, &out->part[j]) * SECTOR;
		need(!out->group[i].limit || sum <= out->group[i].limit, "the group %s may hold %" PRIu64 " bytes and would hold %" PRIu64 NEW_TABLE,
		     out->group[i].name, out->group[i].limit, sum);
	}
	free(pieces(out, &used));
}

/* ---- device-mapper: what Android calls /dev/block/mapper/NAME -------------------------- */

static int control = -1;

static struct dm_ioctl *dm(unsigned long request, const char *name, uint32_t flags, const void *data, size_t bytes, uint32_t targets)
{
	size_t total = sizeof(struct dm_ioctl) + (bytes > 256 ? bytes : 256);
	struct dm_ioctl *io = get(total);

	io->version[0] = DM_VERSION_MAJOR;
	io->data_size = total;
	io->data_start = sizeof(*io);
	io->flags = flags;
	io->target_count = targets;
	strncpy(io->name, name, sizeof(io->name) - 1);
	if (bytes)
		memcpy(io + 1, data, bytes);
	if (ioctl(control, request, io)) {
		free(io);
		return NULL;
	}
	return io;
}

static struct dm_ioctl *mapped(const char *name)
{
	return dm(DM_DEV_STATUS, name, 0, NULL, 0, 0);
}

static void open_control(void)
{
	control = open("/dev/device-mapper", O_RDWR | O_CLOEXEC);
	if (control < 0)
		control = open("/dev/mapper/control", O_RDWR | O_CLOEXEC);
	need(control >= 0, "cannot open the device mapper: %s. Restart the recovery and try again", strerror(errno));
}

/* Nobody may use a partition whose place changes. */
static void idle(const char *name)
{
	struct dm_ioctl *io = mapped(name);

	need(io || errno == ENXIO, "cannot look at %s: %s", name, strerror(errno));
	need(!io || !io->open_count, "%s is in use. Restart the recovery and try again", name);
	free(io);
}

static void unmap(const char *name)
{
	struct dm_ioctl *io = dm(DM_DEV_REMOVE, name, 0, NULL, 0, 0);

	need(io || errno == ENXIO, "cannot remove %s: %s", name, strerror(errno));
	free(io);
}

/* An existing device keeps its number and gets the new sectors. A recovery that remembers
 * /dev/block/dm-N finds the right partition there afterwards. */
static void map(const struct table *t, const struct partition *p, dev_t super)
{
	size_t each = sizeof(struct dm_target_spec) + 40;
	uint8_t *data = get(p->extents * each);
	uint64_t at = 0, bytes = 0;
	struct dm_ioctl *io = mapped(p->name);
	dev_t device, found;
	char path[96];
	int fd = -1;

	for (uint32_t i = 0; i < p->extents; i++) {
		const struct extent *e = &t->extent[p->first + i];
		struct dm_target_spec *target = (void *)(data + i * each);

		target->sector_start = at;
		target->length = e->sectors;
		target->next = each;
		strcpy(target->target_type, "linear");
		snprintf((char *)(target + 1), 40, "%u:%u %" PRIu64, major(super), minor(super), (uint64_t)e->start);
		at += e->sectors;
	}
	if (!io)
		io = dm(DM_DEV_CREATE, p->name, 0, NULL, 0, 0);
	need(io, "cannot map %s: %s", p->name, strerror(errno));
	free(io);
	io = dm(DM_TABLE_LOAD, p->name, 0, data, p->extents * each, p->extents);
	need(io, "cannot map %s: %s", p->name, strerror(errno));
	free(io);
	io = dm(DM_DEV_SUSPEND, p->name, 0, NULL, 0, 0);	/* without a flag: go on, with the new sectors */
	need(io, "cannot map %s: %s", p->name, strerror(errno));
	device = makedev(io->dev >> 8 & 0xfff, (io->dev & 0xff) | (io->dev >> 12 & 0xfff00));
	free(io);
	free(data);

	/* Another program makes the link, a moment later. An old one leads to another partition. */
	snprintf(path, sizeof(path), "/dev/block/mapper/%s", p->name);
	for (int tries = 0; tries < 100 && fd < 0; tries++) {
		fd = open(path, O_RDWR | O_CLOEXEC);
		if (fd >= 0) {
			bytes = size_of(fd, &found, path);
			if (found == device)
				break;
			close(fd);
			fd = -1;
			errno = ESTALE;
		}
		usleep(100000);
	}
	need(fd >= 0, "cannot open %s: %s", path, errno == ESTALE ? "it leads to another partition" : strerror(errno));
	need(bytes == at * SECTOR, "%s has %" PRIu64 " bytes and should have %" PRIu64, path, bytes, at * SECTOR);
	need(!ioctl(fd, BLKFLSBUF, 0), "cannot flush %s: %s", path, strerror(errno));
	close(fd);
}

/* ---- the commands ----------------------------------------------------------------------- */

static int do_list(const char *path)
{
	struct disk d;
	struct table t;

	open_disk(&d, path, 0);
	for (unsigned slot = 0; slot < 2; slot++) {
		load(&d, slot, &t);
		printf("table of slot %c\n", 'a' + slot);
		for (uint32_t i = 0; i < t.head.partitions.count; i++) {
			printf("  %-20s %12" PRIu64, t.part[i].name, sectors_of(&t, &t.part[i]) * SECTOR);
			for (uint32_t j = 0; j < t.part[i].extents; j++)
				printf("%s%" PRIu64 "+%" PRIu64, j ? "," : "  at ", (uint64_t)t.extent[t.part[i].first + j].start,
				       (uint64_t)t.extent[t.part[i].first + j].sectors);
			putchar('\n');
		}
	}
	return 0;
}

/* A recovery that formatted the data has taken the partitions of its slot away, and one that
 * started before "super" was there never made them. */
static int do_open(const char *path, const char *slot, char **names, int count)
{
	struct disk d;
	struct table t;
	char name[NAME + 1];

	need(!strcmp(slot, "_a") || !strcmp(slot, "_b"), "the slot has to be _a or _b");
	open_disk(&d, path, 0);
	need(d.device, "%s is not a partition", path);
	load(&d, slot[1] - 'a', &t);
	open_control();
	for (int i = 0; i < count; i++) {
		snprintf(name, sizeof(name), "%s%s", names[i], slot);
		for (uint32_t j = 0; j < t.head.partitions.count; j++) {
			struct dm_ioctl *io;

			if (strcmp(t.part[j].name, name) || !t.part[j].extents)
				continue;
			io = mapped(name);
			if (!io)
				map(&t, &t.part[j], d.device);
			free(io);
		}
	}
	close(d.fd);
	return 0;
}

static uint64_t number(const char *text)
{
	char *end;
	uint64_t n;

	errno = 0;
	n = strtoull(text, &end, 10);
	need(*text >= '0' && *text <= '9' && !*end && !errno, "not a number: %s", text);
	return n;
}

static int do_resize(const char *path, const char *slot, char **rows, int count, int write)
{
	struct disk d;
	struct table old, new, check;
	struct wish *wishes = get(count * sizeof(*wishes));
	uint8_t *blob, *back;
	size_t bytes;
	unsigned index;
	int *damaged;

	need(!strcmp(slot, "_a") || !strcmp(slot, "_b"), "the slot has to be _a or _b");
	need(count > 0, "no partition given");
	index = slot[1] - 'a';
	for (int i = 0; i < count; i++) {
		char *mark = strchr(rows[i], '=');
		uint64_t size;

		need(mark && mark > rows[i] && mark - rows[i] < NAME - 2, "not NAME=BYTES: %s", rows[i]);
		size = number(mark + 1);
		need(size && size % BLOCK == 0, "%s is no size for a partition", mark + 1);
		snprintf(wishes[i].name, sizeof(wishes[i].name), "%.*s%s", (int)(mark - rows[i]), rows[i], slot);
		wishes[i].sectors = size / SECTOR;
		need(find(wishes, count, wishes[i].name) == &wishes[i], "%s is given twice", wishes[i].name);
	}
	open_disk(&d, path, write);
	need(index < d.geometry.slots, "super has no table for slot %s", slot);
	load(&d, index, &old);
	plan(&d, &old, wishes, count, &new);
	for (int i = 0; i < count; i++)
		printf("%-15s %11" PRIu64 " -> %11" PRIu64 "\n", wishes[i].name, sectors_of(&old, wishes[i].old) * SECTOR, wishes[i].sectors * SECTOR);
	for (uint32_t i = 0; i < old.head.partitions.count; i++)
		if (leftover(&old, &old.part[i]))
			printf("%-15s left from a finished update, goes\n", old.part[i].name);
	blob = pack(&d, &new, &bytes);
	need(!parse(blob, &d, &check), "the new partition table is not valid");
	if (d.device) {
		open_control();
		for (uint32_t i = 0; i < old.head.partitions.count; i++)
			if (find(wishes, count, old.part[i].name) || leftover(&old, &old.part[i]))
				idle(old.part[i].name);
	}
	if (!write)
		return 0;

	if (d.device)
		for (uint32_t i = 0; i < old.head.partitions.count; i++)
			if (leftover(&old, &old.part[i]))
				unmap(old.part[i].name);
	back = get(d.geometry.room);
	damaged = get(d.geometry.slots * sizeof(*damaged));
	for (unsigned i = 0; i < d.geometry.slots; i++) {
		take(d.fd, back, d.geometry.room, place(&d, i, 0), path);
		damaged[i] = parse(back, &d, &check) != NULL;
	}
	for (int pass = 0; pass < 2; pass++)
		for (unsigned i = 0; i < d.geometry.slots; i++) {
			int backup = pass == damaged[i];

			put(d.fd, blob, bytes, place(&d, i, backup), path);
			settle(d.fd, d.device, path);
			take(d.fd, back, bytes, place(&d, i, backup), path);
			need(!memcmp(blob, back, bytes), "the partition table does not read back as written");
		}
	if (d.device)
		for (uint32_t i = 0; i < new.head.partitions.count; i++)
			if (find(wishes, count, new.part[i].name))
				map(&new, &new.part[i], d.device);
	close(d.fd);
	return 0;
}

/* SHA-256 of the first bytes, read from the storage and not from memory where that is possible. */
static void sum_of(const char *path, uint64_t bytes, uint8_t sum[32])
{
	uint8_t *data = get(CHUNK);
	struct sha s;
	int fd = open(path, O_RDONLY | O_DIRECT | O_CLOEXEC);

	if (fd < 0)
		fd = open(path, O_RDONLY | O_CLOEXEC);
	need(fd >= 0, "cannot open %s: %s", path, strerror(errno));
	need(bytes % BLOCK == 0, "%" PRIu64 " is not a multiple of %u", bytes, BLOCK);
	need(size_of(fd, NULL, path) >= bytes, "%s is too small", path);
	sha_start(&s);
	for (uint64_t at = 0; at < bytes;) {
		size_t n = bytes - at < CHUNK ? bytes - at : CHUNK;

		take(fd, data, n, at, path);
		sha_add(&s, data, n);
		at += n;
	}
	sha_end(&s, sum);
	close(fd);
	free(data);
}

static int do_hash(const char *path, const char *bytes)
{
	uint8_t sum[32];

	sum_of(path, number(bytes), sum);
	puts(hex(sum));
	return 0;
}

struct entry {
	uint64_t at;		/* where its data begins in the zip */
	uint32_t packed, bytes;
	int method;
};

static uint32_t le(const uint8_t *p, int bytes)
{
	uint32_t n = 0;

	while (bytes--)
		n = n << 8 | p[bytes];
	return n;
}

/* One entry of a zip. The installer's own zip needs no Zip64: it and its entries stay below 4 GiB. */
static struct entry find_entry(int fd, uint64_t bytes, const char *name, const char *path)
{
	size_t length = strlen(name), tail = bytes < 65557 ? bytes : 65557;
	uint8_t *end = get(tail), *list, local[30];
	struct entry e = { 0 };
	ssize_t i;

	take(fd, end, tail, bytes - tail, path);
	for (i = (ssize_t)tail - 22; i >= 0; i--)
		if (le(end + i, 4) == 0x06054b50)
			break;
	need(i >= 0, "%s is not a whole zip" NEW_ZIP, path);

	uint32_t rows = le(end + i + 10, 2), size = le(end + i + 12, 4), start = le(end + i + 16, 4);

	need(rows != 0xffff && start != 0xffffffff && (uint64_t)start + size <= bytes - tail + i, "%s has an unknown form" NEW_ZIP, path);
	list = get(size);
	take(fd, list, size, start, path);
	for (uint32_t at = 0; rows--;) {
		const uint8_t *row = list + at;

		need(size - at >= 46 && le(row, 4) == 0x02014b50 && size - at - 46 >= le(row + 28, 2) + le(row + 30, 2) + le(row + 32, 2),
		     "%s has a damaged list of files" NEW_ZIP, path);
		if (le(row + 28, 2) == length && !memcmp(row + 46, name, length)) {
			e = (struct entry){ le(row + 42, 4), le(row + 20, 4), le(row + 24, 4), le(row + 10, 2) };
			need(!(le(row + 8, 2) & 1) && (e.method == 0 || e.method == 8), "%s in the zip is packed in an unknown way" NEW_ZIP, name);
			take(fd, local, 30, e.at, path);
			need(le(local, 4) == 0x04034b50, "%s in the zip is damaged" NEW_ZIP, name);
			e.at += 30 + le(local + 26, 2) + le(local + 28, 2);
			need(e.at + e.packed <= bytes, "%s in the zip is cut off" NEW_ZIP, name);
			free(list);
			free(end);
			return e;
		}
		at += 46 + le(row + 28, 2) + le(row + 30, 2) + le(row + 32, 2);
	}
	stop("the zip has no %s", name);
}

static int open_target(const char *path, uint64_t bytes, const char *name, dev_t *device)
{
	int read_only = 0, fd = open(path, O_RDWR | O_EXCL | O_CLOEXEC);

	need(fd >= 0, "cannot open %s: %s", path, errno == EBUSY ? "it is in use" : strerror(errno));
	need(size_of(fd, device, path) >= bytes, "%s is too small for %s", path, name);
	if (*device && !ioctl(fd, BLKROGET, &read_only) && read_only) {
		read_only = 0;
		need(!ioctl(fd, BLKROSET, &read_only), "%s cannot be written: %s", path, strerror(errno));
		close(fd);
		fd = open(path, O_RDWR | O_EXCL | O_CLOEXEC);
		need(fd >= 0, "cannot open %s: %s", path, strerror(errno));
	}
	return fd;
}

/* An image of up to WHOLE bytes is unpacked and compared before the first write, a larger one goes in pieces. */
static int do_write(const char *path, const char *size, const char *want, const char *zip, const char *name)
{
	uint64_t bytes = number(size), done = 0, at = 0;
	int whole = bytes <= WHOLE;
	uint8_t *in = get(CHUNK), *out = get(whole ? bytes + CHUNK : CHUNK), sum[32];
	int source = open(zip, O_RDONLY | O_CLOEXEC), fd, state = Z_OK;
	struct entry e;
	struct sha s;
	z_stream z = { 0 };
	dev_t device;

	need(source >= 0, "cannot open %s: %s%s", zip, strerror(errno), cable(zip));
	e = find_entry(source, size_of(source, NULL, zip), name, zip);
	need(e.bytes == bytes && bytes % BLOCK == 0, "%s in the zip has %u bytes and should have %" PRIu64 NEW_ZIP, name, e.bytes, bytes);
	fd = open_target(path, bytes, name, &device);

	need(inflateInit2(&z, -15) == Z_OK, "not enough memory is free");
	sha_start(&s);
	while (done < bytes) {
		uint8_t *to = whole ? out + done : out;
		size_t have = bytes - done < CHUNK ? bytes - done : CHUNK;

		if (e.method == 0) {
			take(source, to, have, e.at + done, zip);
		} else {
			z.next_out = to;
			z.avail_out = CHUNK;	/* more than "have" at the end, to notice an entry that is too long */
			while (z.avail_out && state == Z_OK) {
				if (!z.avail_in) {
					size_t n = e.packed - at < CHUNK ? e.packed - at : CHUNK;

					need(n, "%s in the zip is cut off" NEW_ZIP, name);
					take(source, in, n, e.at + at, zip);
					at += n;
					z.next_in = in;
					z.avail_in = n;
				}
				state = inflate(&z, Z_NO_FLUSH);
			}
			need((state == Z_OK || state == Z_STREAM_END) && CHUNK - z.avail_out == have, "%s in the zip is damaged" NEW_ZIP, name);
		}
		sha_add(&s, to, have);
		if (!whole)
			put(fd, to, have, done, path);
		done += have;
	}
	sha_end(&s, sum);
	need(!strcmp(hex(sum), want), "%s in the zip is not what its list says" NEW_ZIP, name);
	if (whole)
		put(fd, out, bytes, 0, path);
	settle(fd, device, path);
	close(fd);
	sum_of(path, bytes, sum);
	need(!strcmp(hex(sum), want), "%s does not read back as written", path);
	return 0;
}

int main(int argc, char **argv)
{
	const char *super = "/dev/block/by-name/super";

	setvbuf(stdout, NULL, _IOLBF, 0);
	if (argc > 3 && !strcmp(argv[1], "-s")) {
		super = argv[2];
		argc -= 2;
		argv += 2;
	}
	if (argc == 2 && !strcmp(argv[1], "list"))
		return do_list(super);
	if (argc > 3 && !strcmp(argv[1], "open"))
		return do_open(super, argv[2], argv + 3, argc - 3);
	if (argc > 3 && !strcmp(argv[1], "fit"))
		return do_resize(super, argv[2], argv + 3, argc - 3, 0);
	if (argc > 3 && !strcmp(argv[1], "resize"))
		return do_resize(super, argv[2], argv + 3, argc - 3, 1);
	if (argc == 4 && !strcmp(argv[1], "hash"))
		return do_hash(argv[2], argv[3]);
	if (argc == 7 && !strcmp(argv[1], "write"))
		return do_write(argv[2], argv[3], argv[4], argv[5], argv[6]);
	fputs("list | open SLOT NAME ... | fit SLOT NAME=BYTES ... | resize SLOT NAME=BYTES ... | hash TARGET BYTES | "
	      "write TARGET BYTES SHA256 ZIP ENTRY\nSHA-256 of super.c: " SOURCE "\n", stderr);
	return 2;
}

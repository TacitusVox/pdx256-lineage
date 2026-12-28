// SPDX-License-Identifier: MIT
/* Stands in for the phone's storage and device mapper. It is linked around super.c, which stays as it is:
 *   gcc -U_FORTIFY_SOURCE super.c test_phone.c -lz -Wl,--wrap=open,--wrap=fstat,--wrap=ioctl,--wrap=pread,--wrap=pwrite,--wrap=fsync,--wrap=usleep
 * The folder $PHONE is the phone:
 *   named/NAME   what a partition holds. named/super holds all of super
 *   mapper/NAME  one line for each range of a mapped partition, as "dmsetup table" prints it
 *   sideload/    what the recovery shows as /sideload while a PC sends a zip
 *   mounts       as /proc/mounts. A mounted partition is in use
 *   NAME.link    "OTHER N": the link /dev/block/mapper/NAME leads to OTHER the next N times, or nowhere if that is "-"
 *   NAME.busy    somebody has it open     NAME.ro  it is write-protected     NAME.deaf  it keeps its old sectors
 *   log          every call that matters, in order
 * CUT=N:BYTES  the power goes during write number N, after BYTES of it
 * FLIP=N       write number N stores a wrong bit. Memory still has the right one, until it is flushed
 * SHORT=1      reads and writes do 4096 bytes at most, and every third one is interrupted first
 * CABLE=N      the cable of the sideload comes loose after N bytes of the zip */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <linux/dm-ioctl.h>
#include <linux/fs.h>
#include <stdarg.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/sysmacros.h>
#include <unistd.h>

int __real_open(const char *path, int flags, ...);
int __real_fstat(int fd, struct stat *st);
int __real_ioctl(int fd, unsigned long request, void *arg);
ssize_t __real_pread(int fd, void *data, size_t bytes, off_t at);
ssize_t __real_pwrite(int fd, const void *data, size_t bytes, off_t at);
int __real_fsync(int fd);

enum { ORDINARY, SIDELOAD, CONTROL, DISK };
static struct file {
	int kind, direct, count;
	dev_t device;
	char name[64];
	uint64_t bytes;
	struct { uint64_t at, bytes, start; } range[200];
} files[64];
static int writes, calls;
static uint64_t sent;		/* over the cable */
static struct { int set; uint8_t good; uint64_t at; char name[64]; } memory;	/* where memory and storage differ */

static int fail(int error)
{
	errno = error;
	return -1;
}

static char *in(const char *form, const char *name)
{
	static char path[16][512];
	static int n;
	char *p = path[n = (n + 1) % 16], end[128];

	snprintf(end, sizeof(end), form, name);
	snprintf(p, sizeof(path[0]), "%s/%s", getenv("PHONE"), end);
	return p;
}

static void note(const char *form, ...) __attribute__((format(printf, 1, 2)));
static void note(const char *form, ...)
{
	FILE *f = fopen(in("%s", "log"), "a");
	va_list args;

	va_start(args, form);
	vfprintf(f, form, args);
	va_end(args);
	fputc('\n', f);
	fclose(f);
}

static int users(const char *name)
{
	int n = !access(in("%s.busy", name), F_OK);
	FILE *f = fopen(in("%s", "mounts"), "r");
	char line[600], *own = realpath(in("mapper/%s", name), NULL);

	while (f && own && fgets(line, sizeof(line), f)) {
		char *behind;

		line[strcspn(line, " \n")] = 0;
		behind = realpath(line, NULL);
		n += behind && !strcmp(behind, own);
		free(behind);
	}
	free(own);
	if (f)
		fclose(f);
	return n;
}

/* ---- device numbers and links ------------------------------------------------------------ */

/* A mapped partition has a number of its own, for as long as its file is the same. Super is 259:7. */
static unsigned minor_of(const char *name)
{
	struct stat st;

	return stat(in("mapper/%s", name), &st) ? 0 : st.st_ino % 0xfffff + 1;
}

/* Another program makes and corrects these links, a moment after the device has changed. */
static void set_link(const char *name, const char *other, int times)
{
	FILE *f = fopen(in("%s.link", name), "w");

	fprintf(f, "%s %d\n", other, times);
	fclose(f);
}

/* Where the link leads this time. False if it is not there yet. */
static int follow(const char *name, char to[64])
{
	FILE *f = fopen(in("%s.link", name), "r");
	int times = 0;

	snprintf(to, 64, "%s", name);
	if (!f)
		return 1;
	if (fscanf(f, "%63s %d", to, &times) != 2)
		abort();
	fclose(f);
	if (times > 1)
		set_link(name, to, times - 1);
	else
		unlink(in("%s.link", name));
	return strcmp(to, "-");
}

/* ---- files --------------------------------------------------------------------------------- */

/* The name behind /dev/block/FOLDER/ or $PHONE/FOLDER/, or NULL */
static const char *inside(const char *path, const char *phone, const char *here)
{
	const char *own = in("%s/", here);

	return !strncmp(path, phone, strlen(phone)) ? path + strlen(phone) : !strncmp(path, own, strlen(own)) ? path + strlen(own) : NULL;
}

int __wrap_open(const char *path, int flags, ...)
{
	const char *name = inside(path, "/dev/block/by-name/", "named"), *dm = name ? NULL : inside(path, "/dev/block/mapper/", "mapper");
	struct file new = { .kind = DISK, .direct = !!(flags & O_DIRECT), .device = makedev(259, 7) };
	int fd, sideload = !strncmp(path, "/sideload/", 10);

	if (!strcmp(path, "/dev/device-mapper")) {
		fd = __real_open("/dev/null", O_RDWR | O_CLOEXEC);
		files[fd] = (struct file){ .kind = CONTROL };
		return fd;
	}
	if (!name && !dm) {
		fd = __real_open(sideload ? in("%s", path + 1) : path, flags);
		if (fd >= 0)
			files[fd] = (struct file){ .kind = sideload ? SIDELOAD : ORDINARY };
		return fd;
	}
	if (dm) {
		unsigned long long at, sectors, start;
		FILE *f;

		if (!follow(dm, new.name)) {
			note("no link %s", dm);
			return fail(ENOENT);
		}
		f = fopen(in("mapper/%s", new.name), "r");
		if (!f)
			return -1;
		while (fscanf(f, "%llu %llu linear 259:7 %llu\n", &at, &sectors, &start) == 3) {
			new.range[new.count].at = at * 512;
			new.range[new.count].bytes = sectors * 512;
			new.range[new.count++].start = start * 512;
			new.bytes = (at + sectors) * 512;
		}
		fclose(f);
		new.device = makedev(254, minor_of(new.name));
	} else {
		snprintf(new.name, sizeof(new.name), "%s", name);
	}
	if (flags & O_EXCL && users(new.name))
		return fail(EBUSY);
	fd = __real_open(name ? in("named/%s", name) : in("%s", "named/super"), (flags & O_ACCMODE) | O_CLOEXEC);
	if (fd < 0)
		return -1;
	if (name) {
		struct stat st;

		__real_fstat(fd, &st);
		new.bytes = st.st_size;
	}
	files[fd] = new;
	note("open %s%s%s%s", new.name, (flags & O_ACCMODE) == O_RDWR ? " rw" : "", flags & O_EXCL ? " alone" : "", new.direct ? " direct" : "");
	return fd;
}

int __wrap_fstat(int fd, struct stat *st)
{
	int bad = __real_fstat(fd, st);

	if (!bad && files[fd].kind == DISK) {
		st->st_mode = S_IFBLK | 0600;
		st->st_rdev = files[fd].device;
	}
	return bad;
}

/* ---- the device mapper, after dm-ioctl.c, dm-table.c and dm-linear.c in drivers/md of Linux 6.6 ---- */

/* The new sectors wait in NAME.next until the device goes on. The storage of the phone has blocks of 4096 bytes. */
static int load(const struct dm_ioctl *io, const char *next)
{
	const char *end = (const char *)io + io->data_size, *spec = (const char *)io, *behind = spec + sizeof(*io);
	uint32_t step = io->data_start;
	unsigned long long at = 0, start;
	struct stat super;
	FILE *f = fopen(next, "w");
	int good = io->target_count > 0 && !stat(in("%s", "named/super"), &super);

	for (uint32_t i = 0; good && i < io->target_count; i++) {
		const struct dm_target_spec *t;
		const char *text;
		char more;

		if (step % 8 || step + sizeof(*t) >= (size_t)(end - spec) || spec + step < behind) {
			good = 0;
			break;
		}
		spec += step;
		t = (const void *)spec;
		text = spec + sizeof(*t);
		behind = memchr(text, 0, end - text);
		good = behind++ && t->sector_start == at && t->length && !strcmp(t->target_type, "linear") &&
		       sscanf(text, "259:7 %llu%c", &start, &more) == 1 && start % 8 == 0 && t->length % 8 == 0 &&
		       start < super.st_size / 512ull && t->length <= super.st_size / 512ull - start;
		if (good)
			fprintf(f, "%llu %llu linear %s\n", at, (unsigned long long)t->length, text);
		at += t->length;
		step = t->next;
	}
	fclose(f);
	return good ? 0 : fail(EINVAL);
}

/* The device stays the same one and only its sectors change. */
static void resume(const char *name, const char *live, const char *next)
{
	FILE *from = fopen(next, "r"), *to;
	int c;

	if (!from)
		return;
	if (access(in("%s.deaf", name), F_OK)) {
		to = fopen(live, "w");
		while ((c = fgetc(from)) != EOF)
			fputc(c, to);
		fclose(to);
		unlink(in("%s.ro", name));
	}
	fclose(from);
	unlink(next);
}

static int mapper(unsigned long request, struct dm_ioctl *io)
{
	const char *name = io->name, *live = in("mapper/%s", name), *next = in("%s.next", name);
	int there = !access(live, F_OK);
	uint64_t minor;

	if (io->flags || *io->uuid)
		abort();			/* nobody has needed them here yet */
	if (io->version[0] != DM_VERSION_MAJOR || io->version[1] > DM_VERSION_MINOR || io->data_size < offsetof(struct dm_ioctl, data))
		return fail(EINVAL);
	if (request == DM_DEV_CREATE && (!*name || strchr(name, '/')))
		return fail(EINVAL);
	if (request == DM_DEV_CREATE ? there : !there || io->dev)
		return fail(there && !io->dev ? EBUSY : ENXIO);
	switch (request) {
	case DM_DEV_STATUS:
		note("status %s", name);
		break;
	case DM_DEV_CREATE:
		note("create %s", name);
		fclose(fopen(live, "w"));
		set_link(name, "-", 2);
		break;
	case DM_DEV_REMOVE:
		if (users(name))
			return fail(EBUSY);
		note("remove %s", name);
		unlink(live);
		unlink(next);
		break;
	case DM_TABLE_LOAD:
		if (load(io, next))
			return -1;
		note("load %s", name);
		break;
	case DM_DEV_SUSPEND:
		resume(name, live, next);
		note("resume %s", name);
		break;
	default:
		return fail(ENOTTY);
	}
	minor = request == DM_DEV_REMOVE ? 0 : minor_of(name);
	io->dev = (minor & 0xff) | 254 << 8 | (minor & ~0xffull) << 12;
	io->open_count = users(name);
	io->data_size = offsetof(struct dm_ioctl, data);
	return 0;
}

int __wrap_ioctl(int fd, unsigned long request, void *arg)
{
	struct file *d = &files[fd];

	if (d->kind == CONTROL)
		return mapper(request, arg);
	if (d->kind != DISK)
		return __real_ioctl(fd, request, arg);
	if (request == BLKGETSIZE64) {
		*(uint64_t *)arg = d->bytes;
	} else if (request == BLKFLSBUF) {
		note("flush %s", d->name);
		if (!strcmp(memory.name, d->name))
			memory.set = 0;
	} else if (request == BLKROGET) {
		*(int *)arg = !access(in("%s.ro", d->name), F_OK);
	} else if (request == BLKROSET) {
		unlink(in("%s.ro", d->name));
	} else {
		return fail(ENOTTY);
	}
	return 0;
}

/* ---- reading and writing ------------------------------------------------------------------- */

/* Where a byte of a partition lies in its file, and how many follow it there */
static uint64_t find(const struct file *d, uint64_t at, size_t *bytes)
{
	uint64_t left = at < d->bytes ? d->bytes - at : 0;

	if (*bytes > left)
		*bytes = left;
	for (int i = 0; i < d->count; i++)
		if (at >= d->range[i].at && at < d->range[i].at + d->range[i].bytes) {
			if (*bytes > d->range[i].at + d->range[i].bytes - at)
				*bytes = d->range[i].at + d->range[i].bytes - at;
			return d->range[i].start + at - d->range[i].at;
		}
	return at;
}

static int interrupted(size_t *bytes)
{
	if (!getenv("SHORT"))
		return 0;
	if (*bytes > 4096)
		*bytes = 4096;
	errno = EINTR;
	return ++calls % 3 == 1;
}

ssize_t __wrap_pread(int fd, void *data, size_t bytes, off_t at)
{
	struct file *d = &files[fd];
	ssize_t n;

	if (interrupted(&bytes))
		return -1;
	if (d->kind == SIDELOAD && getenv("CABLE") && (sent += bytes) > strtoull(getenv("CABLE"), NULL, 10))
		return fail(EIO);
	if (d->kind != DISK)
		return __real_pread(fd, data, bytes, at);
	if (d->direct && (at % 4096 || bytes % 4096 || (uintptr_t)data % 4096))
		return fail(EINVAL);
	note("read %s %llu", d->name, (unsigned long long)at);
	n = __real_pread(fd, data, bytes, find(d, at, &bytes));
	if (memory.set && !d->direct && !strcmp(memory.name, d->name) && memory.at >= (uint64_t)at && memory.at < (uint64_t)at + n)
		((uint8_t *)data)[memory.at - at] = memory.good;
	return n;
}

ssize_t __wrap_pwrite(int fd, const void *data, size_t bytes, off_t at)
{
	struct file *d = &files[fd];
	int number = 0, cut = 0;
	uint8_t bad;
	ssize_t n;
	uint64_t to;

	if (interrupted(&bytes))
		return -1;
	if (d->kind != DISK || !access(in("%s.ro", d->name), F_OK))
		return fail(EPERM);
	note("write %s %llu", d->name, (unsigned long long)at);
	to = find(d, at, &bytes);
	writes++;
	if (getenv("CUT") && sscanf(getenv("CUT"), "%d:%d", &number, &cut) == 2 && number == writes) {
		__real_pwrite(fd, data, (size_t)cut < bytes ? (size_t)cut : bytes, to);
		_exit(9);
	}
	n = __real_pwrite(fd, data, bytes, to);
	if (getenv("FLIP") && atoi(getenv("FLIP")) == writes) {
		memory.set = 1;
		memory.at = at + 40;
		memory.good = ((const uint8_t *)data)[40];
		strcpy(memory.name, d->name);
		bad = memory.good ^ 1;
		__real_pwrite(fd, &bad, 1, to + 40);
	}
	return n;
}

int __wrap_fsync(int fd)
{
	if (files[fd].kind == DISK)
		note("fsync %s", files[fd].name);
	return __real_fsync(fd);
}

int __wrap_usleep(unsigned us)
{
	(void)us;
	note("wait");
	return 0;
}

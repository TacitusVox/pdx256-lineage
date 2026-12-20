// SPDX-License-Identifier: GPL-2.0-only
// User-mode test double. No kernel, device, RF, trigger or physical I/O.
#define _GNU_SOURCE
#include <sys/types.h>
#include <stddef.h>
#include <stdint.h>
#include <stdbool.h>
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <errno.h>
#include <string.h>
#define container_of(p,t,m) ((t *)((char *)(p)-offsetof(t,m)))
#define cap_admin 1
#define CAP_SYS_ADMIN cap_admin
#define GFP_KERNEL 0
#define RPROC_FEAT_ATTACH_ON_RECOVERY 1
enum { RPROC_OFFLINE, RPROC_CRASHED, RPROC_RUNNING, RPROC_ATTACHED, RPROC_DETACHED, RPROC_DELETED };
enum { SYSTEM_RUNNING, SYSTEM_POWER_OFF };
struct device_attribute {int x;};
struct device { struct device *parent; void *data; const char *of_node; int file; };
struct wakeup_source {int held;};
struct firmware {int x;};
struct work_struct {bool busy;};
struct inode {int *i_cdev;};
struct file { struct inode *f_inode; };
struct rproc;
struct rproc_ops {void (*coredump)(struct rproc *);};
struct rproc {
 const char *name, *firmware; struct device dev; struct work_struct crash_handler;
 struct rproc_ops *ops; int power, lock; unsigned int state, crash_cnt;
 bool recovery_disabled, sysfs_read_only, cdev_put_on_release, attach;
 void *cached_table, *table_ptr; size_t table_sz; int cdev;
};
static int system_state = SYSTEM_RUNNING;
typedef uint64_t u64;
#define NSEC_PER_SEC 1000000000L
static u64 fake_now;
static u64 ktime_get_boottime_ns(void){return fake_now;}
static struct wakeup_source ws_sim,ws_extra;
static int fwgets,fwputs,ws_fail,start_inconsistent;
static void (*fw_hook)(void);
static struct firmware fw_sim;
static int admin=1, starts, stops, dumps, cleanups, callbacks, relaxes, fwerr, stoperr, starterr;
#define atomic_read(x) (*(x))
#define atomic_dec_and_test(x) (!--(*(x)))
#define atomic_inc_return(x) (++(*(x)))
#define atomic_inc(x) (++(*(x)))
#define atomic_dec(x) (--(*(x)))
#define mutex_lock(x) do {assert(!*(x)); *(x)=1;} while(0)
#define mutex_unlock(x) do {assert(*(x)); *(x)=0;} while(0)
static int mutex_lock_interruptible(int *v){mutex_lock(v);return 0;}
#define lockdep_assert_held(x) assert(*(x))
#define rproc_has_feature(r,ft) ((r)->attach)
#define work_busy(w) ((w)->busy)
#define capable(c) (admin)
#define of_device_is_compatible(n,v) ((n) && !strcmp((n),(v)))
#define sysfs_emit(buf,fmt,...) snprintf((buf),256,(fmt),__VA_ARGS__)
#define sysfs_streq(a,b) (!strcmp(a,b) || (strlen(a)==strlen(b)+1 && (a)[strlen(b)]=='\n' && !strncmp(a,b,strlen(b))))
#define DEVICE_ATTR_ADMIN_RW(n) struct device_attribute dev_attr_##n
#define devres_alloc(f,n,g) ((void)(f),calloc(1,n))
#define devres_add(d,p) ((d)->data=(p))
#define devres_find(d,a,b,c) ((d)->data)
#define device_create_file(d,a) ((void)(a), (d)->file=1, 0)
#define dev_warn(d,...) ((void)(d))
#define dev_err(d,...) ((void)(d),(void)snprintf(NULL,0,__VA_ARGS__))
#define dev_dbg(d,...) ((void)(d))
#define dev_info(d,...) ((void)(d))
#define pm_relax(d) do { assert((d)==dev->parent); assert(!rproc->lock); relaxes++; } while (0)
#define wakeup_source_register(d,n) (ws_fail ? NULL : (ws_sim.held ? &ws_extra : &ws_sim))
#define __pm_stay_awake(w) assert(!(w)->held++)
#define __pm_relax(w) assert((w)->held-- == 1)
#define wakeup_source_unregister(w) assert(!(w)->held)
static void trace_android_vh_rproc_recovery(struct rproc *r){assert(!r->lock);callbacks++;}
static void dump(struct rproc *r){assert(r->lock && r->state==RPROC_OFFLINE);dumps++;}
static int rproc_stop(struct rproc *r,bool crashed){
 assert(r->lock);assert(r->state==(crashed?RPROC_CRASHED:RPROC_RUNNING));
 stops++; if(!stoperr)r->state=RPROC_OFFLINE;return stoperr;
}
static int rproc_start(struct rproc *r,const struct firmware *fw){
 assert(r->lock && r->state==RPROC_OFFLINE && fw==&fw_sim);
 starts++; if(!starterr && !start_inconsistent)r->state=RPROC_RUNNING;return starterr;
}
static int request_firmware(const struct firmware **fw,const char *name,struct device *dev){
 if(fw_hook)fw_hook();
 *fw=fwerr ? NULL : &fw_sim;
 if(!fwerr)fwgets++;
 return fwerr;
}
#define release_firmware(fw) do{assert((fw)==&fw_sim);fwputs++;}while(0)
#define rproc_resource_cleanup(r) ((void)(r), cleanups++)
#define rproc_unprepare_device(r) ((void)(r))
#define rproc_disable_iommu(r) ((void)(r))
#define rproc_fw_boot(r,fw) rproc_start(r,fw)
#define rproc_attach_recovery(r) (-EINVAL)
#define rproc_attach(r) (-EINVAL)
#define rproc_detach(r) (-EINVAL)
#define kfree(p) free(p)
#define kfree_const(p) ((void)(p))
#define kstrndup(p,len,gfp) strndup(p,len)
#define pr_err(...) ((void)0)

#define DEVICE_ATTR(n,mode,show,store) struct device_attribute dev_attr_##n
#define __user
#define copy_from_user(dst,src,len) (memcpy(dst,src,len),0)

#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Threaded host test. Extract v1.5 R2's real C and run deterministic pthread interleavings.

The test double substitutes pthread mutexes for kernel locks and a read/write
lock for draining a running sysfs callback. It does not model IRQ timing, a real
workqueue, device lifetimes beyond deletion, or PAS hardware.
"""
from pathlib import Path
import argparse
import subprocess
import tempfile

root = Path(__file__).resolve().parents[1]
src = root / 'src/drivers/remoteproc'
core = (src / 'remoteproc_core.c').read_text()
cdev = (src / 'remoteproc_cdev.c').read_text()
mock = (root / 'tests/mock.h').read_text()
def fn(source, name):
    start = source.index('\n' + name + '(') + 1
    return source[start:source.index('\n}', start) + 2] + '\n'

def replace(orig, new):
    global mock
    assert mock.count(orig) == 1, orig
    mock = mock.replace(orig, new)

replace('#include <sys/types.h>', '#include <sys/types.h>\n#include <pthread.h>\n#include <stdatomic.h>')
replace('int power, lock;', 'int power; pthread_mutex_t lock;')
replace('static struct wakeup_source ws_sim,ws_extra;', 'static _Thread_local struct wakeup_source ws_sim,ws_extra;')
replace('static int fwgets,fwputs,ws_fail,start_inconsistent;',
        'static atomic_int fwgets,fwputs; static int ws_fail,start_inconsistent;')
replace('static void (*fw_hook)(void);', 'static void (*fw_hook)(void), (*start_hook)(void);')
replace(' starts++;', ' if(start_hook)start_hook();\n starts++;')
mock = mock[:mock.index('#define mutex_lock(')] + r"""
static _Thread_local pthread_mutex_t *held_lock;
static _Thread_local bool signal_before_lock, hold_before_unlock;
static pthread_barrier_t entered, proceed, contender;
static void rendezvous(pthread_barrier_t *b) {
    int rc = pthread_barrier_wait(b);
    assert(!rc || rc == PTHREAD_BARRIER_SERIAL_THREAD);
}
static void mutex_lock(pthread_mutex_t *lock) {
    assert(!held_lock);
    if (signal_before_lock) {
        signal_before_lock = false;
        /* The late caller must really be contending for the modem lock. */
        assert(pthread_mutex_trylock(lock) == EBUSY);
        rendezvous(&contender);
    }
    assert(!pthread_mutex_lock(lock));
    held_lock = lock;
}
static void mutex_unlock(pthread_mutex_t *lock) {
    assert(held_lock == lock);
    if (hold_before_unlock) {
        hold_before_unlock=false;
        rendezvous(&entered);
        rendezvous(&proceed);
    }
    held_lock = NULL;
    assert(!pthread_mutex_unlock(lock));
}
static int mutex_lock_interruptible(pthread_mutex_t *lock) {mutex_lock(lock); return 0;}
#define lockdep_assert_held(x) assert(held_lock == (x))
""" + mock[mock.index('#define rproc_has_feature'):]
for name in ('rproc', 'r'):
    mock = mock.replace(name + '->lock', '(held_lock==&' + name + '->lock)')

text = mock + core[core.index('enum mss_mode {'):core.index('static int rproc_boot_recovery(')]
for name in ['static int rproc_boot_recovery','int rproc_trigger_recovery',
             'static void rproc_crash_handler_work','static int rproc_do_boot',
             'int rproc_mss_start','int rproc_boot','static int mss_shutdown_locked',
             'int rproc_mss_stop','bool rproc_mss_close','static int rproc_do_shutdown',
             'int rproc_user_shutdown','int rproc_shutdown','int rproc_set_firmware']:
    text += fn(core,name)
for name in ['static int rproc_cdev_open','static ssize_t rproc_cdev_write','static int rproc_cdev_release']:
    text += fn(cdev,name)
text += r"""
static pthread_rwlock_t attr_gate = PTHREAD_RWLOCK_INITIALIZER;
static pthread_mutex_t rproc_list_mutex = PTHREAD_MUTEX_INITIALIZER;
static void device_remove_file(struct device *dev, struct device_attribute *attr)
{
    assert(!held_lock);
    if (attr == &dev_attr_xperia_mss_retry) {
        /* Prove a callback is active while removal begins. */
        assert(pthread_rwlock_trywrlock(&attr_gate) == EBUSY);
        rendezvous(&contender);
        assert(!pthread_rwlock_wrlock(&attr_gate));
        assert(!pthread_rwlock_unlock(&attr_gate));
    }
}
#define flush_work(w) assert(!(w)->busy)
#define rproc_delete_debug_dir(r) ((void)0)
#define list_del_rcu(n) ((void)0)
#define synchronize_rcu() ((void)0)
#define device_del(d) ((void)0)
#define rproc_char_device_remove(r) ((void)0)
""" + fn(core, 'int rproc_del')
text += r"""
static struct rproc r;
static struct rproc_ops ops={dump};
static struct device parent={.of_node="qcom,sun-modem-pas"};
static struct inode node={&r.cdev};
static struct file owner={&node}, other={&node};
static char command[64];
static ssize_t written;
#define T_CONFIRM_TIME (120ULL*NSEC_PER_SEC)
#define T_GAP_TIME (600ULL*NSEC_PER_SEC)
static void balanced(void) { assert(!held_lock && !ws_sim.held && !ws_extra.held); }
static int policy(const char *name)
{
    ssize_t res=xperia_mss_store(&r.dev,NULL,name,strlen(name));
    balanced();
    return res==(ssize_t)strlen(name) ? 0 : (int)res;
}
static ssize_t attempt(void);
static void encode(const char *op)
{
    struct mss_policy *p=r.dev.data;
    int n=snprintf(command,sizeof(command),"%s %u %llu",op,p->park_crash,
                   (unsigned long long)p->park_ns);
    assert(n>0 && n<(int)sizeof(command));
}
static void init_park(unsigned episode)
{
    starts=stops=dumps=cleanups=callbacks=relaxes=0;
    fwgets=fwputs=0;
    fw_hook=start_hook=NULL;
    r=(struct rproc){.name="4080000.remoteproc-mss",.dev.parent=&parent,
        .firmware="modem.mdt",.state=RPROC_OFFLINE,.ops=&ops};
    assert(!pthread_mutex_init(&r.lock,NULL));
    mss_prepare_policy(&r);
    mss_add_policy(&r);
    assert(!rproc_cdev_open(&node,&owner));
    assert(rproc_cdev_write(&owner,"start",5,NULL)==5);
    assert(!rproc_set_cdev_release(&r,true));
    assert(!policy("arm-managed"));
    fake_now=10000000000ULL;
    assert(episode>=1 && episode<=3);
    for(unsigned i=1;i<=episode;i++) {
        rproc_crash_handler_work(&r.crash_handler);
        assert(rproc_mss_parked(&r) && r.power==1 && starts==i && stops==i);
        assert(fwgets==i && fwputs==i && r.crash_cnt==i);
        encode("restart");
        char line[256];
        if(i>1) {
            assert(xperia_mss_retry_show(&r.dev,NULL,line)>0 &&
                   strstr(line,"gate=cooldown ") && strstr(line,"wait_s=480 "));
            fake_now+=T_GAP_TIME-T_CONFIRM_TIME-1;
        } else fake_now+=MSS_RETRY_MIN_NS-1;
        assert(attempt()==-EBUSY && starts==i && fwgets==i);
        fake_now++;
        assert(xperia_mss_retry_show(&r.dev,NULL,line)>0 && strstr(line,"gate=ready "));
        if(i==episode) break;
        assert(attempt()==(ssize_t)strlen(command));
        encode("confirm");
        fake_now+=T_CONFIRM_TIME;
        assert(attempt()==(ssize_t)strlen(command));
    }
    assert(!pthread_barrier_init(&entered,NULL,2));
    assert(!pthread_barrier_init(&proceed,NULL,2));
    assert(!pthread_barrier_init(&contender,NULL,2));
}
static void hold_fetch(void) {
    assert(!held_lock && ws_sim.held);
    rendezvous(&entered);
    rendezvous(&proceed);
}
static void hold_start(void) {
    assert(held_lock==&r.lock && ws_sim.held);
    rendezvous(&entered);
    rendezvous(&proceed);
}
static ssize_t attempt(void)
{
    assert(!pthread_rwlock_rdlock(&attr_gate));
    ssize_t rc=xperia_mss_retry_store(&r.dev,NULL,command,strlen(command));
    balanced();
    assert(!pthread_rwlock_unlock(&attr_gate));
    return rc;
}
static void *retry(void *unused) { written=attempt(); return NULL; }
static void *remove_thread(void *unused) { assert(!rproc_del(&r)); balanced(); return NULL; }
static void close_owner(void) { assert(!rproc_cdev_release(&node,&owner)); balanced(); }
enum scenario { CLOSE_FETCH, DUP_FETCH, REMOVE_FETCH, STOP_FETCH, SHUTDOWN_FETCH, CLOCK_FETCH,
                EXTRA_FAULT, CLOSE_START, DUP_START, FAULT_START, SCENARIOS };
static void *late_thread(void *mode)
{
    enum scenario op=*(enum scenario*)mode;
    signal_before_lock=true;
    if(op==CLOSE_START) close_owner();
    else if(op==DUP_START) assert(attempt()==-EBUSY);
    else { assert(op==FAULT_START); rproc_crash_handler_work(&r.crash_handler); }
    assert(!signal_before_lock);
    balanced();
    return NULL;
}
static void finish(void)
{
    balanced();
    free(r.dev.data);
    assert(!pthread_mutex_destroy(&r.lock));
    assert(!pthread_barrier_destroy(&entered));
    assert(!pthread_barrier_destroy(&proceed));
    assert(!pthread_barrier_destroy(&contender));
}
static void run(enum scenario op,unsigned episode)
{
    pthread_t writer, follower;
    bool late=op>=CLOSE_START;
    init_park(episode);
    if(late) start_hook=hold_start;
    else fw_hook=hold_fetch;
    assert(!pthread_create(&writer,NULL,retry,NULL));
    rendezvous(&entered);
    if(late) {
        assert(!pthread_create(&follower,NULL,late_thread,&op));
        rendezvous(&contender);
    } else {
        char status[256];
        assert(xperia_mss_retry_show(&r.dev,NULL,status)>0 && strstr(status,"gate=fetching "));
        assert(rproc_cdev_open(&node,&other)==-EBUSY);
        switch(op) {
        case CLOSE_FETCH:
            close_owner();
            assert(!r.power && cleanups==1 && policy("release")==-EBUSY);
            break;
        case DUP_FETCH:
            assert(attempt()==-EBUSY);
            break;
        case REMOVE_FETCH:
            assert(!pthread_create(&follower,NULL,remove_thread,NULL));
            rendezvous(&contender);
            assert(r.state==RPROC_OFFLINE && r.power==1 && !cleanups);
            assert(policy("stock")==-EBUSY);
            break;
        case STOP_FETCH:
            assert(rproc_cdev_write(&owner,"stop",4,NULL)==4);
            break;
        case SHUTDOWN_FETCH:
            assert(!rproc_shutdown(&r));
            break;
        case CLOCK_FETCH:
            /* Only the writer passed its first timer check. The test clock
             * is frozen by both barriers during this mutation. */
            fake_now--;
            break;
        case EXTRA_FAULT:
            rproc_crash_handler_work(&r.crash_handler);
            break;
        default: assert(0);
        }
    }
    rendezvous(&proceed);
    assert(!pthread_join(writer,NULL));
    if(late || op==REMOVE_FETCH) assert(!pthread_join(follower,NULL));
    bool started=late || op==DUP_FETCH;
    assert(written==(started ? (ssize_t)strlen(command) : -EBUSY));
    assert(starts==episode+started && fwgets==episode+1 && fwputs==episode+1 && !callbacks);
    struct mss_policy *p=r.dev.data;
    assert(!p->fetching && !p->confirmed && p->restart_count==episode-1+started);
    /* A close after an earlier successful recovery permanently ends the series. */
    assert(p->retry_used==(started || (episode>1 && op==CLOSE_FETCH)));
    if(op==REMOVE_FETCH) {
        assert(r.state==RPROC_DELETED && p->removing && !r.power && cleanups==1);
        close_owner();
    } else {
        if(op==FAULT_START) {
            assert(p->mode==MSS_PARKED && r.crash_cnt==episode+1 && r.power==1 && dumps==episode+1);
            assert(attempt()==-EBUSY);
        }
        if(op==EXTRA_FAULT) assert(p->extra_fault && attempt()==-EBUSY);
        if(op==CLOCK_FETCH) {
            char status[256];
            assert(xperia_mss_retry_show(&r.dev,NULL,status)>0 &&
                   strstr(status,"gate=cooldown ") && strstr(status,"wait_s=1 "));
            assert(attempt()==-EBUSY && starts==episode && fwgets==episode+1);
        }
        if(op==DUP_START || op==DUP_FETCH) assert(r.state==RPROC_RUNNING && r.power==1);
        if(op!=CLOSE_FETCH && op!=CLOSE_START) close_owner();
        assert(!policy("release"));
    }
    assert(!r.power && cleanups==1 && stops==episode+started && !callbacks);
    finish();
}
/* Freeze the winner inside the modem lock immediately before its first
 * unlock. The losing operation has to encounter the locked mutex. A worker
 * arriving after confirmation models an event that was not pending when
 * the kernel checked work_busy(). */
enum ack_order {
    CONFIRM_FIRST_DUP, CONFIRM_FIRST_FAULT, FAULT_FIRST, CLOSE_FIRST,
    CONFIRM_FIRST_CLOSE, REMOVE_FIRST, ACK_SCENARIOS
};
static ssize_t ack_result[2];
static void *ordered(void *arg)
{
    int k=*(int *)arg;
    enum ack_order op=(enum ack_order)(k/2);
    int second=k%2;
    hold_before_unlock=!second;
    signal_before_lock=second;
    if((!second && op==FAULT_FIRST) || (second && op==CONFIRM_FIRST_FAULT))
        rproc_crash_handler_work(&r.crash_handler);
    else if((!second && op==CLOSE_FIRST) || (second && op==CONFIRM_FIRST_CLOSE))
        close_owner();
    else if(!second && op==REMOVE_FIRST)
        mss_begin_removal(&r);
    else
        ack_result[second]=attempt();
    assert(!signal_before_lock && !hold_before_unlock);
    balanced();
    return NULL;
}
static void run_ack(enum ack_order op,unsigned episode)
{
    init_park(episode);
    assert(attempt()==(ssize_t)strlen(command));
    fake_now+=T_CONFIRM_TIME;
    encode("confirm");
    pthread_t first, second;
    int a=2*op,b=a+1;
    ack_result[0]=ack_result[1]=0;
    assert(!pthread_create(&first,NULL,ordered,&a));
    rendezvous(&entered);
    assert(!pthread_create(&second,NULL,ordered,&b));
    rendezvous(&contender);
    rendezvous(&proceed);
    assert(!pthread_join(first,NULL));
    assert(!pthread_join(second,NULL));
    bool accepted=op==CONFIRM_FIRST_DUP || op==CONFIRM_FIRST_CLOSE || op==CONFIRM_FIRST_FAULT;
    struct mss_policy *p=r.dev.data;
    assert(ack_result[0]==(accepted ? (ssize_t)strlen(command) : 0));
    assert(ack_result[1]==((!accepted || op==CONFIRM_FIRST_DUP) ? -EBUSY : 0));
    assert(starts==episode+1 && fwgets==starts && fwputs==starts);
    assert(!p->fetching && p->restart_count==episode && !callbacks);
    assert(p->confirmed==(op==CONFIRM_FIRST_DUP));
    if(op==FAULT_FIRST || op==CONFIRM_FIRST_FAULT) {
        assert(rproc_mss_parked(&r) && r.crash_cnt==episode+1 && r.power==1);
        fake_now+=MSS_RETRY_MIN_NS;
        bool eligible=op==CONFIRM_FIRST_FAULT && episode<3;
        char line[256];
        assert(xperia_mss_retry_show(&r.dev,NULL,line)>0);
        assert(strstr(line,eligible?"gate=cooldown ":"gate=spent "));
        if(eligible) assert(strstr(line,"wait_s=420 "));
        assert(p->retry_used==!eligible);
        encode("restart");
        fake_now+=T_GAP_TIME-T_CONFIRM_TIME-MSS_RETRY_MIN_NS-1;
        assert(attempt()==-EBUSY && starts==episode+1 && fwgets==starts);
        fake_now++;
        assert(xperia_mss_retry_show(&r.dev,NULL,line)>0);
        assert(strstr(line,eligible?"gate=ready ":"gate=spent "));
        assert(p->retry_used==!eligible);
    }
    if(op==REMOVE_FIRST) assert(p->removing);
    if(op!=CLOSE_FIRST && op!=CONFIRM_FIRST_CLOSE) close_owner();
    assert(!p->confirmed && p->retry_used && !r.power && cleanups==1);
    assert(stops==episode+1 && !callbacks);
    finish();
}
int main(int argc,char **argv)
{
    int rounds=atoi(argv[1]);
    assert(rounds>0);
    for(int i=0;i<rounds;i++) {
        for(unsigned episode=1;episode<=3;episode++) {
            for(enum scenario op=CLOSE_FETCH;op<SCENARIOS;op++)run(op,episode);
            for(enum ack_order order=CONFIRM_FIRST_DUP;order<ACK_SCENARIOS;order++)run_ack(order,episode);
        }
    }
    int modes=3*(SCENARIOS+ACK_SCENARIOS);
    printf("PASS  %d pthread interleavings x %d rounds = %d scenarios. Simulated hardware.\n",
           modes,rounds,modes*rounds);
    return 0;
}
"""
parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--rounds',type=int,default=500)
parser.add_argument('--sanitize',choices=['address,undefined','thread'])
args=parser.parse_args()
opts=['-std=gnu11','-Wall','-Wextra','-Werror','-Wno-unused-parameter','-Wno-sign-compare',
      '-Wno-unused-function','-O2','-pthread']
if args.sanitize:
    opts+=['-g','-fno-omit-frame-pointer','-no-pie','-fsanitize='+args.sanitize]
with tempfile.TemporaryDirectory() as tmp:
    source=Path(tmp)/'concurrent.c'
    source.write_text(text)
    binary=source.with_suffix('')
    subprocess.run(['cc',*opts,str(source),'-o',str(binary)],check=True,timeout=30)
    subprocess.run([str(binary),str(args.rounds)],check=True,timeout=60)

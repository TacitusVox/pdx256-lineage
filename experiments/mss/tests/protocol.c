// SPDX-License-Identifier: GPL-2.0-only
// Host-only protocol bridge. Linked to the actual extracted kernel functions.
// Simulate firmware calls, time and hardware. Do not synthesize sysfs replies.
static struct rproc rp;
static struct rproc_ops ops = { dump };
static struct device parent = { .of_node = "qcom,sun-modem-pas" };
static struct inode node = { &rp.cdev };
static struct file owner = { &node };
static const char *scenario;
static int park_ticks, ticks_running;
/* Synthetic incident timestamps on a suspend-inclusive clock. */
#define FIRST_PARK 1825123456789ULL
#define SECOND_PARK 2144654321987ULL
#define FIRST_RETURN (SECOND_PARK-217ULL*NSEC_PER_SEC)
static bool burst_case;
static bool is(const char *s) { return !strcmp(s,scenario); }
static void fault(void)
{
    rp.crash_handler.busy=true;
    rproc_crash_handler_work(&rp.crash_handler);
    rp.crash_handler.busy=false;
    park_ticks=0;
    fprintf(stderr,"FAULT %u %llu\n",rp.crash_cnt,(unsigned long long)fake_now);
}
static void tick(unsigned int seconds)
{
    struct mss_policy *p=rp.dev.data;
    if (burst_case && rp.crash_cnt==1 && p->mode==MSS_ARMED && ticks_running++==0) {
        // The first LOADED sample was eleven seconds after the return.
        assert(seconds==10);
        seconds=11;
    }
    if (is("burst01-sleep") && rp.crash_cnt==1 && p->mode==MSS_ARMED &&
            seconds==30 && !p->confirmed)
        seconds=240;  // Miss all remaining service observations.
    fake_now+=(u64)seconds*NSEC_PER_SEC;
    if (burst_case && p->mode==MSS_ARMED) {
        if (!rp.crash_cnt) {
            assert(fake_now==FIRST_PARK);
            fault();
            fake_now+=9ULL*NSEC_PER_SEC; // simulated observation lag
        } else if (rp.crash_cnt==1 && fake_now>=SECOND_PARK) {
            u64 observed=fake_now;
            fake_now=SECOND_PARK;
            fault();   // Crash independent of the worker, even if not yet confirmed.
            fake_now=observed;
        }
        puts("OK");
        return;
    }
    assert(fake_now < 100000ULL*NSEC_PER_SEC);
    if (p->mode==MSS_ARMED && (!rp.crash_cnt || p->confirmed)) {
        if(rp.crash_cnt<3) fault();
        if(is("slept")) fake_now+=1500ULL*NSEC_PER_SEC;
    } else if (p->mode==MSS_PARKED) {
        if(is("fault-parked") && ++park_ticks==1) fault();
    } else if (p->mode==MSS_ARMED && p->retry_used) {
        ticks_running++;
        if(is("rapid") && ticks_running==4) fault();
    }
    puts("OK");
}
static void measure(void)
{
    char a[256],b[256],c[256];
    assert(xperia_mss_show(&rp.dev,NULL,a)>0);
    assert(xperia_mss_diag_show(&rp.dev,NULL,b)>0);
    assert(xperia_mss_retry_show(&rp.dev,NULL,c)>0);
    puts(rp.state==RPROC_RUNNING?"running":rp.state==RPROC_OFFLINE?"offline":"other");
    fputs(a,stdout); fputs(b,stdout); fputs(c,stdout);
}
int main(int argc, char **argv)
{
    char msg[160];
    assert(argc==2);
    scenario=argv[1];
    setvbuf(stdout,NULL,_IOLBF,0);
    // Start before the first synthetic crash.
    burst_case=!strncmp(scenario,"burst01",7);
    fake_now=burst_case ? FIRST_PARK-20ULL*NSEC_PER_SEC : 1604555555555ULL;
    rp=(struct rproc){ .name="4080000.remoteproc-mss",.dev.parent=&parent,
                       .firmware="modem.mdt",.state=RPROC_OFFLINE,.ops=&ops };
    mss_prepare_policy(&rp);
    mss_add_policy(&rp);
    assert(!rproc_cdev_open(&node,&owner));
    assert(rproc_cdev_write(&owner,"start",5,NULL)==5);
    assert(!rproc_set_cdev_release(&rp,true));
    unsigned int steps=0;
    while(fgets(msg,sizeof(msg),stdin)) {
        assert(++steps<4000 && strchr(msg,'\n'));
        if(!strcmp(msg,"M\n")) measure();
        else if(!strcmp(msg,"U\n")) printf("%llu\n",(unsigned long long)(fake_now/NSEC_PER_SEC));
        else if(!strncmp(msg,"T ",2)) tick((unsigned int)strtoul(msg+2,NULL,10));
        else if(!strncmp(msg,"A ",2) || !strncmp(msg,"R ",2)) {
            size_t n=strlen(msg+2);
            if(is("timeout") && rp.crash_cnt==2) starterr=-ETIMEDOUT;
            if(burst_case && !strncmp(msg+2,"restart 1 ",10)) {
                assert(fake_now>=FIRST_PARK+90ULL*NSEC_PER_SEC && fake_now<=FIRST_RETURN);
                fake_now=FIRST_RETURN; // align simulated return to the observed interval
            }
            fprintf(stderr,"CLOCK %llu %s",(unsigned long long)fake_now,msg+2);
            ssize_t res=msg[0]=='A' ? xperia_mss_store(&rp.dev,NULL,msg+2,n) :
                                      xperia_mss_retry_store(&rp.dev,NULL,msg+2,n);
            fprintf(stderr,"STORE %s",msg+2);
            if(res==(ssize_t)n && !strncmp(msg+2,"restart ",8)) ticks_running=0;
            if(is("lost-reply") && !strncmp(msg+2,"restart ",8)) res=-EIO;
            puts(res==(ssize_t)n?"OK":"NO");
        } else assert(0);
        assert(!rp.lock && !ws_sim.held && !ws_extra.held && fwgets==fwputs);
        assert(rp.power==1 && ((struct mss_policy *)rp.dev.data)->starter==&owner);
        assert(starts==1+(int)((struct mss_policy *)rp.dev.data)->restart_count);
    }
    fprintf(stderr,"END %d %d %d\n",starts-1,stops,callbacks);
    free(rp.dev.data);
    return 0;
}

// SPDX-License-Identifier: GPL-2.0-only
static struct rproc r;
static struct device parent;
static struct rproc_ops ops={dump};
static int cases;
static void reset(const char *name,const char *of)
{
 assert(!r.lock && !ws_sim.held && !ws_extra.held && fwgets==fwputs);
 free(r.dev.data);
 fake_now=123456789ULL;
 fwgets=fwputs=ws_fail=start_inconsistent=0;
 fw_hook=NULL;
 system_state=SYSTEM_RUNNING;
 starts=stops=dumps=cleanups=callbacks=relaxes=fwerr=stoperr=starterr=0;
 admin=1;
 parent=(struct device){.of_node=of};
 r=(struct rproc){.name=name, .firmware="modem.mdt", .dev.parent=&parent, .ops=&ops,
                 .state=RPROC_RUNNING,.power=1};
 mss_prepare_policy(&r); mss_add_policy(&r);
 cases++;
}
static void init(void){reset("4080000.remoteproc-mss","qcom,sun-modem-pas"); assert(r.dev.file);}
static int cmd(const char *v)
{
 ssize_t res = xperia_mss_store(&r.dev,NULL,v,strlen(v));
 assert(!r.lock && !ws_sim.held);
 return res==(ssize_t)strlen(v)?0:(int)res;
}
static void event(void)
{
 r.crash_handler.busy=true;
 rproc_crash_handler_work(&r.crash_handler);
 r.crash_handler.busy=false;
 assert(!r.lock && !ws_sim.held);
}
static void park(void){
 assert(cmd("arm")==0);event();
 assert(rproc_mss_parked(&r) && !starts && stops==1 && dumps==1 && !callbacks && relaxes==1);
}
static struct inode phone_node={&r.cdev};
static struct file owner={&phone_node}, other={&phone_node};
static char diagnostics[256];

static void expect_diag(const char *sub)
{
 assert(xperia_mss_diag_show(&r.dev,NULL,diagnostics)>0);
 assert(strstr(diagnostics,sub));
 assert(!r.lock);
}
static void start_one(void)
{
 init();
 r.state=RPROC_OFFLINE;r.power=0;
 assert(!rproc_cdev_open(&phone_node,&owner));
 assert(rproc_cdev_write(&owner,"start",5,NULL)==5);
 assert(r.power==1 && r.state==RPROC_RUNNING && starts==1);
 assert(!rproc_set_cdev_release(&r,true));
 expect_diag("arm=shutdown-on-close arm-managed=ready close=1 opens=1 starter=1");
 assert(cmd("arm\n")==-EBUSY);
}
static void managed(void)
{
 start_one();
 assert(!cmd("arm-managed\n"));expect_diag("managed=1 draining=0");
}
static void closed(void)
{
 assert(!rproc_cdev_release(&phone_node,&owner));
 assert(!r.lock);
}
static void test_managed(void)
{
 char line[256];
 managed();event();assert(rproc_mss_parked(&r) && starts==1 && stops==1 && !callbacks);
 assert(r.power==1 && r.crash_cnt==1 && !cleanups);
 assert(cmd("resume")==-EOPNOTSUPP && starts==1 && !callbacks);
 assert(cmd("stock")==-EBUSY && cmd("release")==-EBUSY);
 assert(rproc_mss_stop(&r,&other)==-EHOSTDOWN);
 assert(rproc_user_shutdown(&r)==-EHOSTDOWN && r.power==1);
 assert(rproc_boot(&r)==-EHOSTDOWN && r.power==1);
 closed();assert(!r.power && cleanups==1 && stops==1);
 assert(xperia_mss_show(&r.dev,NULL,line)>0 && !strcmp(line,"parked votes=0 crashes=1\n"));
 assert(!cmd("release") && starts==1);expect_diag("managed=0");
 assert(!rproc_cdev_open(&phone_node,&other));
 assert(rproc_cdev_write(&other,"start",5,NULL)==5 && r.power==1 && starts==2);
 assert(!rproc_cdev_release(&phone_node,&other));assert(cleanups==2 && !r.power);
 managed();event();event();assert(r.crash_cnt==1 && !callbacks && stops==1 && relaxes==2);
 managed();event();assert(rproc_cdev_write(&owner,"stop",4,NULL)==4);
 assert(cleanups==1 && !r.power && stops==1 && cmd("release")==-EBUSY);
 assert(rproc_cdev_write(&owner,"stop",4,NULL)==-EINVAL);
 assert(rproc_cdev_open(&phone_node,&other)==-EBUSY);
 closed(); assert(!cmd("release") && cleanups==1 && stops==1);
 managed();event();assert(!rproc_shutdown(&r) && !r.power);
 assert(cmd("release")==-EBUSY && cmd("resume")==-EOPNOTSUPP);
 closed();assert(!cmd("release") && cleanups==1);
 managed();closed();assert(!r.power && stops==1 && cleanups==1);
 assert(xperia_mss_show(&r.dev,NULL,line)>0 && !strcmp(line,"closed votes=0 crashes=0\n"));
 assert(rproc_boot(&r)==-EHOSTDOWN);
 assert(rproc_cdev_open(&phone_node,&other)==-EBUSY);
 r.crash_handler.busy=true; assert(cmd("release")==-EBUSY); event();
 assert(!callbacks && !r.crash_cnt && stops==1 && starts==1);
 assert(!cmd("release") && !rproc_boot(&r));
 managed();assert(!rproc_mss_stop(&r,&owner));
 expect_diag("draining=1");assert(!r.power && cleanups==1);
 assert(rproc_boot(&r)==-EHOSTDOWN && cmd("stock")==-EBUSY && cmd("release")==-EBUSY);
 assert(rproc_cdev_open(&phone_node,&other)==-EBUSY);
 closed();assert(cleanups==1 && !cmd("release"));
 managed();assert(!rproc_shutdown(&r));
 assert(!r.power && cmd("release")==-EBUSY);closed();assert(!cmd("release") && cleanups==1);
 managed();assert(rproc_cdev_write(&owner,"start",5,NULL)==-EBUSY && r.power==1);
 assert(rproc_boot(&r)==-EBUSY && r.power==1 && starts==1);
 assert(rproc_cdev_open(&phone_node,&other)==-EBUSY);
 assert(!rproc_set_cdev_release(&r,true) && rproc_set_cdev_release(&r,false)==-EBUSY);
 assert(r.cdev_put_on_release);assert(!cmd("stock"));closed();assert(!r.power && stops==1);
 managed();stoperr=-EIO;event();assert(callbacks==1 && !rproc_mss_parked(&r) && !dumps);
 managed();stoperr=-EIO;closed();assert(stops==1 && r.power==1 && !cleanups);
 expect_diag("starter=0 managed=0");
 managed();stoperr=-EIO;assert(rproc_mss_stop(&r,&owner)==-EIO && r.power==1);
 stoperr=0;closed();assert(stops==2 && cleanups==1 && !r.power);
 managed();r.state=RPROC_DELETED;r.dev.parent=NULL;closed();
 assert(rproc_cdev_open(&phone_node,&other)==-ENODEV && !stops);
 start_one();assert(!rproc_cdev_open(&phone_node,&other));
 assert(cmd("arm-managed")==-EBUSY);expect_diag("arm-managed=open-count");
 start_one();assert(!rproc_boot(&r));assert(cmd("arm-managed")==-EBUSY);
 expect_diag("arm-managed=vote-count");assert(!rproc_shutdown(&r));
 expect_diag("arm-managed=no-exclusive-start");
 start_one();assert(!rproc_set_cdev_release(&r,false));expect_diag("arm-managed=no-close-flag");
 assert(cmd("arm-managed")==-EBUSY);closed();assert(r.power==1 && !stops);
 start_one();r.attach=true;assert(cmd("arm-managed")==-EBUSY);expect_diag("arm=attach-recovery");
 start_one();r.crash_handler.busy=true;assert(cmd("arm-managed")==-EBUSY);
 expect_diag("arm=worker-busy");r.crash_handler.busy=false;
 start_one();r.recovery_disabled=true;assert(cmd("arm-managed")==-EBUSY);
 expect_diag("arm=recovery-disabled");
 start_one();r.firmware="wrong.mdt";assert(cmd("arm-managed")==-EBUSY);expect_diag("arm=firmware");
 start_one();admin=0;assert(cmd("arm-managed")==-EPERM);
 init();assert(!rproc_cdev_open(&phone_node,&owner));
 assert(!rproc_set_cdev_release(&r,true));assert(cmd("arm-managed")==-EBUSY);
 expect_diag("arm-managed=no-exclusive-start");
 init();r.state=RPROC_OFFLINE;r.power=0;assert(!rproc_cdev_open(&phone_node,&owner));
 assert(!rproc_set_cdev_release(&r,true));assert(!rproc_mss_start(&r,&owner));
 assert(!cmd("arm-managed"));event();closed();assert(!r.power && cleanups==1);
 init();r.state=RPROC_OFFLINE;r.power=0;assert(!rproc_cdev_open(&phone_node,&owner));
 assert(!rproc_set_cdev_release(&r,true));starterr=-EIO;
 assert(rproc_mss_start(&r,&owner)==-EIO && !r.power);
 assert(cmd("arm-managed")==-EBUSY);closed();assert(!stops && !cleanups);
 reset("other","qcom,other");assert(!rproc_cdev_open(&phone_node,&owner));
 assert(!rproc_set_cdev_release(&r,true));closed();assert(!r.power && cleanups==1);
 init();free(r.dev.data);r.dev.data=NULL;assert(cmd("arm-managed")==-EBUSY);
 expect_diag("arm=no-policy");
}

/* Managed recovery. No real sysfs or real modem. */
#define CORRECT "restart 1 123456789"
#define TOKEN_SIZE (sizeof(CORRECT)-1)
static struct mss_policy *policy(void)
{
 return (struct mss_policy *)r.dev.data;
}
static void gate(const char *what)
{
 char line[256];
 assert(xperia_mss_retry_show(&r.dev,NULL,line)>0);
 if (!strstr(line,what)) fprintf(stderr,"case %d expected %s in %s",cases,what,line);
 assert(strstr(line,what));assert(!r.lock);
}
static int attempt(const char *buf,size_t n)
{
 int ret=xperia_mss_retry_store(&r.dev,NULL,buf,n);
 assert(!r.lock && !ws_sim.held && !ws_extra.held && fwgets==fwputs);
 return ret;
}
static int request(void){return attempt(CORRECT,TOKEN_SIZE);}
static void wait_park(void)
{
 managed();event();
 assert(rproc_mss_parked(&r) && policy()->park_ns==fake_now && policy()->park_crash==1);
 assert(!policy()->retry_used && !policy()->extra_fault);
 fake_now+=60ULL*NSEC_PER_SEC;
 gate("gate=ready ");
}
static void reject(const char *why)
{
 gate(why);
 assert(request()==-EBUSY && starts==1 && !callbacks && !policy()->retry_used);
}
enum changes { SAME, CLOSE, STOP, POWER_LOSS, SECOND, DUP, UNBIND, BAD_CFG,
               COUNT, STAMP, PENDING, SIDE_SHUTDOWN, CHANGE_FW, READ_ONLY, MISSING };
static int change;
static void during_lookup(void)
{
 assert(!r.lock && ws_sim.held && policy()->fetching && !policy()->retry_used);
 gate("gate=fetching ");
 switch(change) {
 case SAME: break;
 case CLOSE:
  closed();assert(!r.power && cleanups==1 && !policy()->opens);
  assert(xperia_mss_store(&r.dev,NULL,"release",7)==-EBUSY);break;
 case STOP:assert(!rproc_mss_stop(&r,&owner) && !r.power && cleanups==1);break;
 case POWER_LOSS:system_state=SYSTEM_POWER_OFF;break;
 case SECOND:
  r.crash_handler.busy=true;
  rproc_crash_handler_work(&r.crash_handler);
  r.crash_handler.busy=false;
  assert(policy()->extra_fault && !callbacks && relaxes==2);break;
 case DUP:
  assert(xperia_mss_retry_store(&r.dev,NULL,CORRECT,TOKEN_SIZE)==-EBUSY);
  assert(!ws_extra.held && ws_sim.held && policy()->fetching);
  assert(xperia_mss_store(&r.dev,NULL,"stock",5)==-EBUSY);
  assert(rproc_boot(&r)==-EHOSTDOWN);break;
 case UNBIND:mss_begin_removal(&r);break;
 case BAD_CFG:r.recovery_disabled=true;break;
 case COUNT:r.crash_cnt++;break;
 case STAMP:policy()->park_ns--;break;
 case PENDING:r.crash_handler.busy=true;break;
 case SIDE_SHUTDOWN:assert(!rproc_shutdown(&r));break;
 case CHANGE_FW:r.firmware="other.mdt";break;
 case READ_ONLY:r.sysfs_read_only=true;break;
 case MISSING:r.state=RPROC_DELETED;break;
 default:assert(0);
 }
 assert(!r.lock && ws_sim.held && starts==1);
}
static void test_retry(void)
{
 char out[256],large[96]={0};
 managed();reject("gate=no-park ");expect_diag("v1.5 ");
 event();gate("gate=cooldown crash=1 park_ns=123456789 wait_s=60 used=0 result=0");
 assert(request()==-EBUSY && fwgets==1);
 fake_now--;reject("gate=cooldown ");
 fake_now=123456789ULL+60ULL*NSEC_PER_SEC-1;
 reject("wait_s=1 ");fake_now++;
 gate("gate=ready ");assert(starts==1 && r.state==RPROC_OFFLINE);
 assert(request()==TOKEN_SIZE && r.state==RPROC_RUNNING && starts==2 && r.power==1);
 assert(!cleanups && !callbacks && policy()->managed && policy()->starter==&owner);
 assert(xperia_mss_show(&r.dev,NULL,out)>0 && !strcmp(out,"armed votes=1 crashes=1\n"));
 gate("gate=spent ");gate("used=1 result=0");
 assert(request()==-EBUSY && starts==2);
 /* Queued report delivered immediately after the single start returns. */
 event();assert(rproc_mss_parked(&r) && r.crash_cnt==2 && r.power==1 && !callbacks);
 assert(policy()->park_crash==2 && stops==2 && dumps==2);
 fake_now+=MSS_RETRY_MIN_NS;
 gate("gate=spent ");
 assert(attempt("restart 2 60123456789",strlen("restart 2 60123456789"))==-EBUSY && starts==2);
 closed();assert(cleanups==1 && !r.power);assert(!cmd("release"));
 assert(!rproc_cdev_open(&phone_node,&owner));
 assert(rproc_cdev_write(&owner,"start",5,NULL)==5 && r.power==1 && starts==3);
 assert(!cmd("arm-managed"));event();fake_now+=MSS_RETRY_MIN_NS;
 gate("gate=spent ");assert(request()==-EBUSY && starts==3 && rproc_mss_parked(&r));
 wait_park();assert(attempt(CORRECT "\n",TOKEN_SIZE+1)==TOKEN_SIZE+1);
 closed();assert(stops==2 && !r.power && cleanups==1 && !callbacks);
 assert(!cmd("release"));gate("gate=spent ");
 wait_park();assert(cmd("resume")==-EOPNOTSUPP && cmd("stock")==-EBUSY);
 const char *bad[]={"","start","resume","restart","restart 0 123456789","restart 1 123456788",
  "restart 1 123456790","restart 1 0","RESTART 1 123456789","restart 01 123456789",
  CORRECT " ",CORRECT "\r\n",CORRECT "\n\n",CORRECT " force",CORRECT "0"};
 for(size_t i=0;i<sizeof(bad)/sizeof(*bad);i++)assert(attempt(bad[i],strlen(bad[i]))==-EINVAL);
 assert(attempt(CORRECT "\0",TOKEN_SIZE+1)==-EINVAL);
 assert(attempt(CORRECT "\0x",TOKEN_SIZE+2)==-EINVAL);
 assert(attempt(large,sizeof(large))==-EINVAL && starts==1 && fwgets==1);
 admin=0;assert(request()==-EPERM);admin=1;r.sysfs_read_only=true;
 assert(request()==-EPERM);r.sysfs_read_only=false;ws_fail=1;
 assert(request()==-ENOMEM && !policy()->retry_used && starts==1);
 wait_park();r.power=2;reject("gate=owner ");
 wait_park();closed();reject("gate=owner ");assert(!cmd("release"));reject("gate=no-park ");
 wait_park();assert(!rproc_mss_stop(&r,&owner));reject("gate=owner ");closed();
 wait_park();policy()->starter=NULL;reject("gate=owner ");
 wait_park();policy()->opens=2;reject("gate=owner ");
 wait_park();policy()->draining=true;reject("gate=owner ");
 wait_park();r.cdev_put_on_release=false;reject("gate=owner ");
 wait_park();system_state=SYSTEM_POWER_OFF;reject("gate=configuration ");
 wait_park();r.recovery_disabled=true;reject("gate=configuration ");
 wait_park();r.firmware="wrong.mdt";reject("gate=configuration ");
 wait_park();r.firmware=NULL;reject("gate=configuration ");
 wait_park();r.attach=true;reject("gate=configuration ");
 wait_park();r.crash_handler.busy=true;reject("gate=worker-busy ");
 wait_park();event();reject("gate=extra-fault ");assert(!callbacks && stops==1);
 wait_park();r.crash_cnt++;reject("gate=no-park ");
 wait_park();policy()->park_ns=0;reject("gate=no-park ");
 wait_park();r.state=RPROC_CRASHED;reject("gate=no-park ");
 wait_park();mss_begin_removal(&r);reject("gate=removing ");closed();
 assert(cmd("release")==-EBUSY && !r.power && cleanups==1);
 start_one();mss_begin_removal(&r);expect_diag("arm=removing arm-managed=removing");
 assert(cmd("arm-managed")==-EBUSY && cmd("stock")==-EBUSY);
 managed();closed();reject("gate=no-park ");
 managed();stoperr=-EIO;event();assert(request()==-EBUSY && starts==1 && callbacks==1);
 init();park();assert(request()==-EBUSY && starts==0);
 reset("other","qcom,other");assert(request()==-EPERM && !starts);
 init();free(r.dev.data);r.dev.data=NULL;
 assert(request()==-EBUSY && xperia_mss_retry_show(&r.dev,NULL,out)==-ENODEV);
 wait_park();fwerr=-ENOENT;
 assert(request()==-ENOENT && starts==1 && !callbacks && !policy()->fetching);
 assert(!policy()->retry_used && rproc_mss_parked(&r) && r.power==1);
 fwerr=0;gate("gate=ready ");assert(request()==TOKEN_SIZE && starts==2);
 for(change=SAME;change<=MISSING;change++) {
  wait_park();fw_hook=during_lookup;
  int res=request();
  if(change==SAME || change==DUP) {
   assert(res==TOKEN_SIZE && starts==2 && policy()->retry_used && r.power==1);
  }else {
   assert(res==(change==MISSING ? -ENODEV : -EBUSY));
   assert(!policy()->retry_used && starts==1);
  }
  if(change!=MISSING)assert(!policy()->fetching);
  assert(fwgets==2 && fwputs==2 && !callbacks);
  if(change==CLOSE)assert(!cmd("release") && !r.power && cleanups==1);
 }
 wait_park();starterr=-ETIMEDOUT;
 assert(request()==-ETIMEDOUT && callbacks==1 && starts==2);
 assert(policy()->mode==MSS_FAILED && !rproc_mss_parked(&r) && r.power==1);
 gate("gate=spent ");assert(policy()->retry_result==-ETIMEDOUT);
 assert(request()==-EBUSY && cmd("release")==-EBUSY && cmd("stock")==-EBUSY);
 assert(rproc_boot(&r)==-EHOSTDOWN && starts==2 && callbacks==1);
 closed();assert(!cleanups && r.power==1);
 wait_park();starterr=-EIO;
 assert(request()==-EIO && request()==-EBUSY && callbacks==1 && starts==2);
 wait_park();start_inconsistent=1;
 assert(request()==-EIO && callbacks==1 && policy()->mode==MSS_FAILED);
 managed();fake_now=0;event();reject("gate=no-park ");
 managed();r.crash_cnt=~0U;event();reject("gate=no-park ");
 managed();fake_now=UINT64_MAX-70ULL*NSEC_PER_SEC;
 r.crash_cnt=~0U-1;event();fake_now+=MSS_RETRY_MIN_NS;
 gate("gate=ready ");
 int n=snprintf(out,sizeof(out),"restart %u %llu",~0U,(unsigned long long)policy()->park_ns);
 assert(attempt(out,n)==n && starts==2 && r.power==1 && !callbacks);
 assert(!cmd("stock") && !cmd("arm-managed"));gate("gate=spent ");
}

/* The host stands in for Android service verification. Confirming an incident
 * records the result only. It must never itself make that event reusable.
 */
#define T_CONFIRM_TIME (120ULL*NSEC_PER_SEC)
#define T_GAP_TIME (600ULL*NSEC_PER_SEC)
#define T_PARK_TIME (60ULL*NSEC_PER_SEC)
_Static_assert(MSS_CONFIRM_MIN_NS == T_CONFIRM_TIME, "120-second confirmation");
_Static_assert(MSS_RESTART_GAP_NS == T_GAP_TIME, "600-second restart spacing");
_Static_assert(MSS_RETRY_MIN_NS == T_PARK_TIME, "60-second kernel park floor");
_Static_assert(MSS_RESTART_LIMIT == 3, "three managed starts per policy");
#define ACK_ONE "confirm 1 123456789"
static int send_token(const char *op,unsigned int number,u64 ns,int newline)
{
 char msg[64];
 int n=snprintf(msg,sizeof(msg),"%s %u %llu%s",op,number,
                (unsigned long long)ns,newline?"\n":"");
 assert(n>0 && (size_t)n<sizeof(msg));
 int ret=attempt(msg,n);
 assert(ret<0 || ret==n);
 return ret==n ? 0 : ret;
}
static int latest(const char *op)
{
 return send_token(op,policy()->park_crash,policy()->park_ns,0);
}
static void exact_retry(const char *state,unsigned int crash,u64 ns,
                        unsigned wait,unsigned used,unsigned budget,unsigned confirmed)
{
 char expected[256],actual[256];
 int len=snprintf(expected,sizeof(expected),
          "v1.5 gate=%s crash=%u park_ns=%llu wait_s=%u used=%u result=0 starts=%u confirmed=%u\n",
          state,crash,(unsigned long long)ns,wait,used,budget,confirmed);
 assert(len>0 && (size_t)len<sizeof(expected));
 assert(xperia_mss_retry_show(&r.dev,NULL,actual)==len);
 assert(!strcmp(expected,actual) && !r.lock);
}
static void first_return(void)
{
 wait_park();
 assert(request()==TOKEN_SIZE);
 assert(policy()->last_start_ns==fake_now && policy()->restart_count==1);
 assert(!policy()->confirmed && r.state==RPROC_RUNNING && r.power==1);
 fake_now+=T_CONFIRM_TIME;
}
static void first_confirmed(void)
{
 first_return();
 assert(!latest("confirm") && policy()->confirmed);
}
static void second_park(void)
{
 first_confirmed();
 event();
 exact_retry("cooldown",2,policy()->park_ns,480,0,1,0);
 fake_now+=T_GAP_TIME-T_CONFIRM_TIME;
 gate("gate=ready crash=2 ");
 assert(!policy()->retry_used && !policy()->confirmed && policy()->restart_count==1);
}
static void refuse_confirmation(void)
{
 assert(latest("confirm")==-EBUSY);
 assert(!policy()->confirmed && policy()->retry_used && policy()->restart_count==1);
 assert(starts==2 && fwgets==2 && !callbacks);
}
static void permanently_spent(void)
{
 assert(rproc_mss_parked(&r) && policy()->retry_used);
 fake_now+=2*T_GAP_TIME;
 gate("gate=spent ");
 assert(latest("restart")==-EBUSY && latest("confirm")==-EBUSY);
 assert(policy()->retry_used && !policy()->confirmed);
}
static void test_repeated(void)
{
 /* Simulate three clean incidents and a fourth after the cap. At every
  * boundary check the complete string expected by the phone controller.
  */
 managed();
 exact_retry("no-park",0,0,0,0,0,0);
 u64 previous_ns=0;
 for(unsigned i=1;i<=3;i++) {
  fake_now+=1000000001ULL;
  event();
  u64 ns=fake_now;
  exact_retry("cooldown",i,ns,i==1?60:479,0,i-1,0);
  assert(policy()->park_crash==i && policy()->park_ns==ns && r.power==1);
  if(i>1){
   assert(policy()->last_start_ns==ns-1000000001ULL-T_CONFIRM_TIME);
   fake_now+=T_PARK_TIME;
   exact_retry("cooldown",i,ns,419,0,i-1,0);
   assert(latest("restart")==-EBUSY);
   fake_now=policy()->last_start_ns+T_GAP_TIME-1;
  }else fake_now+=T_PARK_TIME-1;
  exact_retry("cooldown",i,ns,1,0,i-1,0);
  assert(latest("restart")==-EBUSY);
  fake_now++;
  exact_retry("ready",i,ns,0,0,i-1,0);
  if(i>1) {
   assert(send_token("restart",i-1,previous_ns,0)==-EINVAL);
   assert(send_token("restart",i,previous_ns,0)==-EINVAL);
   assert(send_token("restart",i-1,ns,0)==-EINVAL);
   assert(send_token("confirm",i-1,previous_ns,0)<0);
  }
  assert(starts==(int)i && fwgets==(int)i);
  assert(!send_token("restart",i,ns,1));
  assert(starts==(int)i+1 && r.state==RPROC_RUNNING && policy()->last_start_ns==fake_now);
  exact_retry("spent",i,ns,0,1,i,0);
  assert(latest("restart")==-EBUSY && latest("confirm")==-EBUSY);
  fake_now+=119ULL*NSEC_PER_SEC;
  assert(latest("confirm")==-EBUSY);
  fake_now+=NSEC_PER_SEC-1;
  assert(latest("confirm")==-EBUSY);
  fake_now++;
  if(i>1) {
   assert(send_token("confirm",i-1,previous_ns,0)==-EINVAL);
   assert(send_token("confirm",i,previous_ns,0)==-EINVAL);
   assert(send_token("confirm",i-1,ns,0)==-EINVAL);
  }
  assert(!send_token("confirm",i,ns,1));
  exact_retry("spent",i,ns,0,1,i,1);
  assert(latest("confirm")==-EBUSY && latest("restart")==-EBUSY);
  assert(r.state==RPROC_RUNNING && policy()->mode==MSS_ARMED && policy()->managed);
  assert(policy()->starter==&owner && r.power==1 && policy()->opens==1);
  assert(starts==(int)i+1 && fwgets==starts && !cleanups && !callbacks);
  previous_ns=ns;
 }
 fake_now+=4*T_GAP_TIME;
 event();
 assert(r.crash_cnt==4 && policy()->park_crash==4);
 permanently_spent();
 exact_retry("spent",4,policy()->park_ns,0,1,3,0);
 assert(starts==4 && fwgets==4 && stops==4 && dumps==4 && relaxes==4);
 assert(!callbacks && r.power==1 && !cleanups);
 closed();
 assert(stops==4 && !r.power && cleanups==1 && !cmd("release"));
 assert(policy()->restart_count==3 && policy()->retry_used);

 /* No acknowledgment, no second attempt, no matter how much time passes. */
 first_return();fake_now+=T_GAP_TIME;event();permanently_spent();
 first_return();fake_now--;refuse_confirmation();event();permanently_spent();
 first_return();fake_now=policy()->last_start_ns-1;refuse_confirmation();
 first_return();fake_now=0;refuse_confirmation();
 first_confirmed();fake_now=policy()->last_start_ns+1;event();permanently_spent();
 first_confirmed();r.crash_cnt++;event();permanently_spent();
 first_confirmed();r.crash_cnt=~0U;event();permanently_spent();
 first_confirmed();r.crash_cnt=0;event();permanently_spent();

 /* A confirm may not re-authorize older state or a different owner. */
 first_return();assert(!cmd("stock") && !cmd("arm-managed"));
 refuse_confirmation();event();permanently_spent();
 first_confirmed();assert(!cmd("stock") && !cmd("arm-managed"));
 assert(latest("confirm")==-EBUSY);event();permanently_spent();
 first_confirmed();closed();assert(!cmd("release"));
 assert(!rproc_cdev_open(&phone_node,&other));
 assert(rproc_cdev_write(&other,"start",5,NULL)==5 && starts==3);
 assert(!cmd("arm-managed") && latest("confirm")==-EBUSY);
 event();permanently_spent();
 first_return();closed();refuse_confirmation();
 first_return();assert(!rproc_mss_stop(&r,&owner));refuse_confirmation();
 first_return();assert(!rproc_shutdown(&r));refuse_confirmation();
 first_return();mss_begin_removal(&r);refuse_confirmation();
 first_return();r.crash_handler.busy=true;refuse_confirmation();
 first_return();system_state=SYSTEM_POWER_OFF;refuse_confirmation();
 first_return();r.recovery_disabled=true;refuse_confirmation();
 first_return();r.attach=true;refuse_confirmation();
 first_return();r.firmware=NULL;refuse_confirmation();
 first_return();r.firmware="wrong.mdt";refuse_confirmation();
 first_return();r.crash_cnt++;refuse_confirmation();
 first_return();r.state=RPROC_CRASHED;refuse_confirmation();
 first_return();r.power=2;refuse_confirmation();
 first_return();r.power=0;refuse_confirmation();
 first_return();policy()->opens=2;refuse_confirmation();
 first_return();policy()->starter=NULL;refuse_confirmation();
 first_return();policy()->draining=true;refuse_confirmation();
 first_return();r.cdev_put_on_release=false;refuse_confirmation();
 first_return();admin=0;assert(latest("confirm")==-EPERM && !policy()->confirmed);
 first_return();r.sysfs_read_only=true;assert(latest("confirm")==-EPERM && !policy()->confirmed);

 /* Byte count includes optional LF. Embedded NUL and extra bytes must fail. */
 first_return();
 const char *bad[]={"confirm 0 123456789","confirm 01 123456789","confirm 1 0123456789",
  "confirm  1 123456789","confirm 1 123456788","confirm 2 123456789",ACK_ONE " ",
  ACK_ONE "\n\n",ACK_ONE "\r\n",ACK_ONE "0",ACK_ONE " force"};
 for(size_t i=0;i<sizeof(bad)/sizeof(*bad);i++)
  assert(attempt(bad[i],strlen(bad[i]))==-EINVAL);
 assert(attempt(ACK_ONE "\0",sizeof(ACK_ONE))==-EINVAL);
 assert(attempt(ACK_ONE "\0x",sizeof(ACK_ONE)+1)==-EINVAL);
 assert(!policy()->confirmed && fwgets==2 && starts==2 && r.power==1);
 assert(!latest("confirm") && policy()->confirmed);
 assert(latest("confirm")==-EBUSY && starts==2);

 /* Recheck firmware, owner and failures on later incident paths, too. */
 second_park();event();gate("gate=extra-fault ");assert(latest("restart")==-EBUSY);
 second_park();closed();gate("gate=spent ");assert(latest("restart")==-EBUSY);
 second_park();r.crash_handler.busy=true;gate("gate=worker-busy ");assert(latest("restart")==-EBUSY);
 second_park();fwerr=-ENOENT;
 assert(latest("restart")==-ENOENT && !policy()->retry_used && policy()->restart_count==1);
 assert(starts==2 && !callbacks && r.power==1);
 second_park();starterr=-ETIMEDOUT;
 assert(latest("restart")==-ETIMEDOUT && starts==3 && callbacks==1);
 assert(policy()->retry_used && policy()->restart_count==2 && !policy()->confirmed);
 fake_now+=T_CONFIRM_TIME;assert(latest("confirm")==-EBUSY && latest("restart")==-EBUSY);
 assert(starts==3 && fwgets==3 && callbacks==1 && policy()->mode==MSS_FAILED);
 second_park();start_inconsistent=1;
 assert(latest("restart")==-EIO && policy()->mode==MSS_FAILED && callbacks==1);
 second_park();assert(!latest("restart"));fake_now+=T_CONFIRM_TIME;assert(!latest("confirm"));
 event();fake_now+=T_GAP_TIME-T_CONFIRM_TIME;starterr=-EIO;
 assert(latest("restart")==-EIO && starts==4 && policy()->restart_count==3);
 fake_now+=T_CONFIRM_TIME;assert(latest("confirm")==-EBUSY && latest("restart")==-EBUSY);
 assert(starts==4 && callbacks==1 && !policy()->confirmed);
}

/* An unlocked firmware fetch must not mask an invalid clock. */
static void regress_before_commit(void)
{
 assert(!r.lock && ws_sim.held && policy()->fetching);
 assert(policy()->restart_count==1 && !policy()->retry_used);
 gate("gate=fetching ");
 fake_now--;
}
static void lose_previous_return(void)
{
 assert(!r.lock && ws_sim.held && policy()->fetching);
 assert(policy()->restart_count==1 && !policy()->retry_used);
 policy()->last_start_ns=0;
}
static void slow_first_fetch(void)
{
 assert(!r.lock && ws_sim.held && policy()->fetching);
 fake_now+=17ULL*NSEC_PER_SEC;
}
static void test_spacing(void)
{
 /* Full-second boundaries, both sides of the crossing of the two floors,
  * suspend, and a new incident well after the ten-minute gap. */
 const u64 lags[]={T_CONFIRM_TIME,217ULL*NSEC_PER_SEC,
   T_GAP_TIME-T_PARK_TIME-1,T_GAP_TIME-T_PARK_TIME,T_GAP_TIME-T_PARK_TIME+1,
   T_GAP_TIME-1,T_GAP_TIME,T_GAP_TIME+1,4*T_GAP_TIME};
 for(unsigned i=0;i<sizeof(lags)/sizeof(lags[0]);i++){
  first_confirmed();
  u64 start=policy()->last_start_ns;
  u64 park_ns=start+lags[i];
  u64 due=park_ns+T_PARK_TIME;
  if(due<start+T_GAP_TIME)due=start+T_GAP_TIME;
  fake_now=park_ns;
  event();
  assert(policy()->last_start_ns==start);
  exact_retry("cooldown",2,park_ns,(unsigned)((due-park_ns+NSEC_PER_SEC-1)/NSEC_PER_SEC),0,1,0);
  assert(latest("restart")==-EBUSY && starts==2 && fwgets==2);
  fake_now=due-NSEC_PER_SEC-1;
  exact_retry("cooldown",2,park_ns,2,0,1,0);
  fake_now++;
  exact_retry("cooldown",2,park_ns,1,0,1,0);
  assert(latest("restart")==-EBUSY && starts==2 && fwgets==2);
  fake_now=due-1;
  exact_retry("cooldown",2,park_ns,1,0,1,0);
  assert(latest("restart")==-EBUSY && !policy()->retry_used && fwgets==2);
  fake_now++;
  exact_retry("ready",2,park_ns,0,0,1,0);
  assert(!latest("restart") && starts==3 && fwgets==3);
  assert(policy()->last_start_ns==due && policy()->restart_count==2);
  exact_retry("spent",2,park_ns,0,1,2,0);
 }

 /* Synthetic burst 217 seconds after the first restart. Registration for
  * two minutes after the 21 s Android check is a test assumption. */
 const u64 first=1825123456789ULL,second=2144654321987ULL;
 const u64 up=second-217ULL*NSEC_PER_SEC;
 managed();fake_now=first;event();fake_now=up;
 assert(!latest("restart") && policy()->last_start_ns==up);
 fake_now+=141ULL*NSEC_PER_SEC;
 assert(!latest("confirm"));
 fake_now=second;event();
 exact_retry("cooldown",2,second,383,0,1,0);
 fake_now+=95ULL*NSEC_PER_SEC;
 exact_retry("cooldown",2,second,288,0,1,0);
 assert(latest("restart")==-EBUSY && starts==2 && fwgets==2);
 fake_now=up+599ULL*NSEC_PER_SEC;
 assert(latest("restart")==-EBUSY && fwgets==2);
 fake_now+=NSEC_PER_SEC;
 exact_retry("ready",2,second,0,0,1,0);
 assert(send_token("restart",1,first,0)==-EINVAL);
 assert(!latest("restart") && starts==3 && fwgets==3);
 assert(latest("restart")==-EBUSY && starts==3);

 /* If the second crash beat the confirmation, waiting longer cannot help. */
 first_return();fake_now+=97ULL*NSEC_PER_SEC;event();permanently_spent();
 assert(starts==2 && fwgets==2);
 first_return();fake_now--;event();permanently_spent();
 assert(starts==2 && fwgets==2);

 /* Measure from successful hardware return, not the original request. */
 wait_park();
 u64 sent=fake_now;
 fw_hook=slow_first_fetch;
 assert(!latest("restart"));
 fw_hook=NULL;
 assert(policy()->last_start_ns==sent+17ULL*NSEC_PER_SEC);
 fake_now=sent+T_CONFIRM_TIME;
 refuse_confirmation();
 fake_now+=17ULL*NSEC_PER_SEC;
 assert(!latest("confirm"));
 event();
 fake_now=sent+T_GAP_TIME;
 exact_retry("cooldown",2,policy()->park_ns,17,0,1,0);
 assert(latest("restart")==-EBUSY && fwgets==2);
 fake_now+=17ULL*NSEC_PER_SEC;
 assert(!latest("restart") && starts==3);

 /* Clock regressions across an unlocked request_firmware must fail the
  * second guard. No hardware start or extra power vote was consumed. */
 second_park();fw_hook=regress_before_commit;
 assert(latest("restart")==-EBUSY && fwgets==3 && fwputs==3 && starts==2);
 assert(r.power==1 && !policy()->fetching && policy()->restart_count==1);
 exact_retry("cooldown",2,policy()->park_ns,1,0,1,0);
 second_park();fake_now=policy()->last_start_ns-1;
 exact_retry("cooldown",2,policy()->park_ns,600,0,1,0);
 assert(latest("restart")==-EBUSY && fwgets==2 && starts==2);
 second_park();policy()->last_start_ns=0;
 gate("gate=spent ");
 assert(latest("restart")==-EBUSY && fwgets==2 && starts==2);
 second_park();policy()->last_start_ns=policy()->park_ns-T_CONFIRM_TIME+1;
 gate("gate=spent ");
 assert(latest("restart")==-EBUSY && fwgets==2 && starts==2);
 second_park();fw_hook=lose_previous_return;
 assert(latest("restart")==-EBUSY && fwgets==3 && fwputs==3 && starts==2);
 assert(!policy()->fetching && policy()->restart_count==1);
 gate("gate=spent ");

 /* Repeated fault during an otherwise valid long cooldown must stick. */
 first_confirmed();event();
 fake_now+=T_PARK_TIME;
 exact_retry("cooldown",2,policy()->park_ns,420,0,1,0);
 event();fake_now+=T_GAP_TIME;
 gate("gate=extra-fault ");
 assert(latest("restart")==-EBUSY && fwgets==2 && starts==2);
 first_confirmed();event();closed();fake_now+=T_GAP_TIME;
 gate("gate=spent ");
 assert(latest("restart")==-EBUSY && fwgets==2 && starts==2);

 /* A very large monotonic reading cannot wrap the gap into readiness. */
 managed();fake_now=UINT64_MAX-T_PARK_TIME-300ULL*NSEC_PER_SEC;
 event();fake_now+=T_PARK_TIME;
 assert(!latest("restart"));
 fake_now+=T_CONFIRM_TIME;
 assert(!latest("confirm"));event();
 fake_now=UINT64_MAX;
 exact_retry("cooldown",2,policy()->park_ns,300,0,1,0);
 assert(latest("restart")==-EBUSY && starts==2);
}

/* A rejected park must never silently take the generic restart route. */
static void test_no_implicit_start(void)
{
 for(int bad=0;bad<8;bad++){
  managed();
  switch(bad){
  case 0:system_state=SYSTEM_POWER_OFF;break;
  case 1:policy()->starter=NULL;break;
  case 2:r.power=0;break;
  case 3:r.power=2;break;
  case 4:r.cdev_put_on_release=false;break;
  case 5:policy()->opens=2;break;
  case 6:r.firmware="other.mdt";break;
  case 7:r.firmware=NULL;break;
  }
  event();
  assert(r.state==RPROC_OFFLINE && policy()->mode==MSS_FAILED);
  assert(!policy()->restart_count && stops==1 && starts==1 && fwgets==1 && dumps==1);
  assert(callbacks==1 && !rproc_mss_parked(&r));
  fake_now+=T_CONFIRM_TIME;
  assert(request()==-EBUSY && starts==1 && !policy()->confirmed);
 }
 managed();stoperr=-EIO;event();
 assert(policy()->mode==MSS_FAILED && callbacks==1 && r.state==RPROC_CRASHED);
 stoperr=0;assert(rproc_trigger_recovery(&r)==-EBUSY && stops==1 && starts==1);
 first_confirmed();r.cdev_put_on_release=false;event();
 assert(policy()->mode==MSS_FAILED && callbacks==1 && !policy()->confirmed);
 assert(policy()->restart_count==1 && fwgets==2 && starts==2);
 init();event();assert(starts==1 && stops==1 && fwgets==1 && callbacks==1);
}

int main(void)
{
 char out[256];
 init();assert(xperia_mss_diag_show(&r.dev,NULL,out)>0);
 struct inode mock_i={&r.cdev};struct file mock_f={&mock_i};
 assert(!rproc_cdev_open(&mock_i,&mock_f));assert(rproc_cdev_write(&mock_f,"stop",4,NULL)==4);
 init();event();assert(starts==1 && callbacks==1 && r.state==RPROC_RUNNING);
 init();starterr=-ETIMEDOUT;event();assert(starts==1 && callbacks==1 && !rproc_mss_parked(&r));
 init();park();assert(r.power==1);
 assert(xperia_mss_show(&r.dev,NULL,out)>0 && !strcmp(out,"parked votes=1 crashes=1\n"));
 assert(cmd("resume")==0 && starts==1 && r.power==1 && r.state==RPROC_RUNNING);
 assert(cmd("resume")==-EINVAL);event();assert(starts==1 && stops==2 && !callbacks && rproc_mss_parked(&r));
 init();park();event();assert(!callbacks && stops==1 && relaxes==2 && r.crash_cnt==1);
 assert(cmd("release")==-EBUSY && cmd("stock")==-EBUSY && cmd("arm")==-EBUSY);
 assert(rproc_boot(&r)==-EHOSTDOWN && r.power==1 && rproc_set_firmware(&r,"bogus")==-EBUSY);
 init();park();fwerr=-ENOENT;assert(cmd("resume")==-ENOENT && !callbacks && rproc_mss_parked(&r));
 fwerr=0;assert(!cmd("resume") && starts==1);
 init();park();starterr=-ETIMEDOUT;assert(cmd("resume")==-ETIMEDOUT && callbacks==1);
 assert(!rproc_mss_parked(&r) && cmd("resume")==-EINVAL && rproc_boot(&r)==-EHOSTDOWN && starts==1);
 init();stoperr=-EIO;assert(!cmd("arm"));event();assert(!dumps && callbacks==1 && !rproc_mss_parked(&r));
 init();r.power=2;park();assert(!rproc_shutdown(&r) && !cleanups && r.power==1);
 assert(!rproc_shutdown(&r) && cleanups==1 && !r.power && stops==1 && rproc_mss_parked(&r));
 assert(rproc_shutdown(&r)==-EINVAL && !r.power && cleanups==1);
 assert(cmd("resume")==-ENODEV && !starts && !cmd("release") && !rproc_mss_parked(&r));
 assert(!rproc_boot(&r) && r.power==1 && starts==1 && r.state==RPROC_RUNNING);
 init();assert(!rproc_set_cdev_release(&r,true));assert(cmd("arm")==-EBUSY);
 assert(!rproc_set_cdev_release(&r,false));park();assert(rproc_set_cdev_release(&r,true)==-EBUSY);
 struct inode i={&r.cdev};assert(!rproc_cdev_release(&i,NULL) && r.power==1 && !cleanups);
 assert(rproc_user_shutdown(&r)==-EHOSTDOWN && r.power==1 && !cleanups);
 init();assert(!rproc_set_cdev_release(&r,true));assert(!rproc_cdev_release(&i,NULL) && !r.power && cleanups==1);
 init();r.state=RPROC_DELETED;event();assert(!callbacks && !stops && r.state==RPROC_DELETED && relaxes==1);
 assert(!starts && !dumps && !r.crash_cnt && r.power==1);
 assert(rproc_set_cdev_release(&r,true)==-ENODEV && rproc_boot(&r)==-ENODEV);
 init();r.state=RPROC_CRASHED;event();
 assert(relaxes==1 && !callbacks && !stops && !starts && !dumps && !r.crash_cnt && r.state==RPROC_CRASHED);
 init();r.state=RPROC_OFFLINE;event();
 assert(relaxes==1 && callbacks==1 && !stops && !starts && !dumps && !r.crash_cnt && r.state==RPROC_OFFLINE);
 init();park();event();event();assert(relaxes==3 && !callbacks && stops==1 && r.crash_cnt==1);
 init();assert(!cmd("arm"));r.state=RPROC_DELETED;event();assert(relaxes==1 && !callbacks && !stops && !starts);
 reset("unrelated","qcom,other");r.state=RPROC_CRASHED;event();assert(relaxes==1 && !callbacks && !stops && !starts);
 init();assert(!cmd("arm"));assert(rproc_set_cdev_release(&r,true)==-EBUSY);assert(!cmd("stock"));assert(!rproc_set_cdev_release(&r,true));
 init();r.recovery_disabled=true;assert(cmd("arm")==-EBUSY);event();assert(callbacks==1 && !stops);
 init();assert(!cmd("arm"));r.recovery_disabled=true;event();assert(!stops && callbacks==1);
 init();r.crash_handler.busy=true;assert(cmd("arm")==-EBUSY);r.crash_handler.busy=false;park();
 r.crash_handler.busy=true;assert(cmd("resume")==-EBUSY && !starts);
 init();assert(!cmd("arm") && !cmd("stock"));event();assert(starts==1 && callbacks==1);
 init();admin=0;assert(cmd("arm")==-EPERM);admin=1;r.sysfs_read_only=true;assert(cmd("arm")==-EPERM);
 init();r.attach=true;assert(cmd("arm")==-EBUSY);
 init();r.firmware="adsp.mdt";assert(cmd("arm")==-EBUSY);
 init();system_state=SYSTEM_POWER_OFF;assert(cmd("arm")==-EBUSY);
 init();assert(cmd("nonsense")==-EINVAL && cmd("release")==-EBUSY);
 reset("different","qcom,sun-modem-pas");assert(!r.dev.file);event();assert(callbacks==1 && starts==1);
 reset("4080000.remoteproc-mss","different");assert(!r.dev.file);event();assert(callbacks==1 && starts==1);
 init();park();r.recovery_disabled=true;assert(cmd("resume")==-EINVAL && !starts);
 init();r.power=0;assert(cmd("arm")==-EBUSY);
 init();assert(!cmd("arm"));r.power=0;event();assert(!rproc_mss_parked(&r) && callbacks==1);
 test_managed();
 test_retry();
 test_repeated();
 test_spacing();
 test_no_implicit_start();
 free(r.dev.data);
 printf("PASS  %d host scenarios using the patched C functions and simulated hardware.\n",cases);
 return 0;
}

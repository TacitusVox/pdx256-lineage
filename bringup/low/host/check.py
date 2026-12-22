# SPDX-License-Identifier: Apache-2.0
"""Host simulation of the full Lineage DeviceStateMonitor with small fake framework services.

Run check.py /absolute/path/to/the/patched/telephony/java/directory.
Use check.py --stock /absolute/path/to/the/stock/directory for the baseline.
The source directory is read-only. Java compilation and execution use a fresh temp folder.
Requires a local JDK 17 or newer. No Android SDK, Android device or root access.
"""
from pathlib import Path
import subprocess
import sys
import tempfile
import zipfile

TELE = 'com.android.internal.telephony'
STUBS = {
'android.annotation.NonNull': 'public @interface NonNull {}',
'com.android.internal.annotations.VisibleForTesting': 'public @interface VisibleForTesting {}',
'android.app.UiModeManager': '''
public class UiModeManager {
 public static final int PROJECTION_TYPE_AUTOMOTIVE=1;
 public int projection;
 public int getActiveProjectionTypes(){return projection;}
 public interface OnProjectionStateChangedListener {
  void onProjectionStateChanged(int types, java.util.Set<String> packages);
 }
 public void addOnProjectionStateChangedListener(int type,java.util.concurrent.Executor exec,OnProjectionStateChangedListener l){}
}''',
'android.app.AlarmManager': '''
public class AlarmManager {
 public static final int ELAPSED_REALTIME_WAKEUP=2, ELAPSED_REALTIME=3;
 public interface OnAlarmListener {void onAlarm();}
 public record Task(long due,OnAlarmListener callback,android.os.Handler handler){
    public void dispatch(){handler.post(callback::onAlarm);}
 }
 public final java.util.List<Task> jobs=new java.util.ArrayList<>();
 public boolean fail;
 public void setExact(int type,long when,String tag,OnAlarmListener listener,android.os.Handler h){
    if(fail)throw new SecurityException("alarm refused");
    if(type!=ELAPSED_REALTIME_WAKEUP || h==null)throw new AssertionError("Expected elapsed wake alarm on a Handler");
    cancel(listener);
    jobs.add(new Task(when,listener,h));
 }
 public void cancel(OnAlarmListener listener){jobs.removeIf(t->t.callback()==listener);}
 public void drain(){
    for(Task t:java.util.List.copyOf(jobs)){
        if(t.due()<=android.os.SystemClock.now && jobs.remove(t)) t.dispatch();
    }
 }
}''',
'android.content.BroadcastReceiver': 'public abstract class BroadcastReceiver {public abstract void onReceive(Context c,Intent i);}',
'android.content.IntentFilter': 'public class IntentFilter {public void addAction(String a){}}',
'android.content.Intent': '''
public class Intent {
 public String getAction(){return "";}
 public java.util.ArrayList<String> getStringArrayListExtra(String key){return null;}
}''',
'android.content.ContentResolver': '''
public class ContentResolver {
 public boolean badRead,malformed,failObserve,failSwitchRead;
 public int switchReads;
 public Runnable onRegister;
 public final java.util.Map<String,Integer> values=new java.util.HashMap<>();
 public final java.util.Map<String,String> raw=new java.util.HashMap<>();
 public final java.util.Map<android.net.Uri,java.util.List<android.database.ContentObserver>> observers=new java.util.HashMap<>();
 public void registerContentObserver(android.net.Uri u,boolean d,android.database.ContentObserver o){
    if(failObserve)throw new SecurityException("observer unavailable");
    if(d || !"pdx256_low30_enabled".equals(u.key()))throw new AssertionError("unexpected observer");
    if(onRegister!=null)onRegister.run();
    observers.computeIfAbsent(u,x->new java.util.ArrayList<>()).add(o);
 }
 public void unregisterContentObserver(android.database.ContentObserver o){observers.values().forEach(l->l.remove(o));}
 public int observerCount(){return observers.values().stream().mapToInt(java.util.List::size).sum();}
 public Runnable queuedChange(String k){
    android.net.Uri u=android.provider.Settings.Global.getUriFor(k);
    var copy=java.util.List.copyOf(observers.getOrDefault(u,java.util.List.of()));
    return ()->copy.forEach(o->o.dispatch(u));
 }
 public void set(String k,int v){
    values.put(k,v);
    setRaw(k,Integer.toString(v));
 }
 public void setRaw(String k,String v){
    if(v==null)raw.remove(k);else raw.put(k,v);
    queuedChange(k).run();
 }
}''',
'android.database.ContentObserver': '''
public abstract class ContentObserver {
 private final android.os.Handler handler;
 public ContentObserver(android.os.Handler h){handler=java.util.Objects.requireNonNull(h);}
 public void dispatch(android.net.Uri u){handler.post(()->onChange(false,u));}
 public void onChange(boolean self){}
 public void onChange(boolean self,android.net.Uri u){onChange(self);}
}''',
'android.net.Uri':'public record Uri(String key){}',
'android.content.Context': '''
public class Context {
 public static final String POWER_SERVICE="power", BATTERY_SERVICE="battery", CARRIER_CONFIG_SERVICE="carrier",
     UI_MODE_SERVICE="ui", CONNECTIVITY_SERVICE="connectivity", DISPLAY_SERVICE="display", ALARM_SERVICE="alarm";
 public final ContentResolver resolver=new ContentResolver();
 public final android.hardware.display.DisplayManager display=new android.hardware.display.DisplayManager();
 public final android.os.PowerManager power=new android.os.PowerManager();
 public final android.os.BatteryManager battery=new android.os.BatteryManager();
 public final android.app.AlarmManager timers=new android.app.AlarmManager();
 public boolean noAlarmLookup;
 private final java.util.Map<String,Object> services=java.util.Map.of(
     POWER_SERVICE,power,BATTERY_SERVICE,battery,DISPLAY_SERVICE,display,ALARM_SERVICE,timers,
     CONNECTIVITY_SERVICE,new android.net.ConnectivityManager(),UI_MODE_SERVICE,new android.app.UiModeManager());
 public ContentResolver getContentResolver(){return resolver;}
 public Object getSystemService(String name){return services.get(name);}
 public <T> T getSystemService(Class<T> cls){
    if(noAlarmLookup && cls==android.app.AlarmManager.class)
        throw new AssertionError("suppression must not look up alarm service");
    for(Object s:services.values())if(cls.isInstance(s))return cls.cast(s);
    return null;
 }
 public Intent registerReceiver(BroadcastReceiver r,IntentFilter f,String permission,android.os.Handler h){return null;}
 public java.util.concurrent.Executor getMainExecutor(){return Runnable::run;}
}''',
'android.hardware.display.DisplayManager':'''
public class DisplayManager {
 public interface DisplayListener {void onDisplayAdded(int id);void onDisplayRemoved(int id);void onDisplayChanged(int id);}
 public final java.util.List<DisplayListener> listeners=new java.util.ArrayList<>();
 public final android.view.Display display=new android.view.Display();
 public android.view.Display[] getDisplays(){return new android.view.Display[]{display};}
 public void registerDisplayListener(DisplayListener l,android.os.Handler h){listeners.add(l);}
 public void change(boolean lit){
    display.lit=lit;
    listeners.forEach(l->l.onDisplayChanged(0));
 }
}''',
'android.hardware.radio.V1_0.DeviceStateType':'''
public class DeviceStateType {public static final int POWER_SAVE_MODE=0, CHARGING_STATE=1, LOW_DATA_EXPECTED=2;}''',
'android.hardware.radio.network.IndicationFilter':'''
public class IndicationFilter {
 public static final int ALL=127,SIGNAL_STRENGTH=1,FULL_NETWORK_STATE=2,DATA_CALL_DORMANCY_CHANGED=4,
 LINK_CAPACITY_ESTIMATE=8,PHYSICAL_CHANNEL_CONFIG=16,REGISTRATION_FAILURE=32,BARRING_INFO=64,DISPLAY_NETWORK_TYPE_CHANGED=128;
}''',
'android.view.Display':'''
public class Display {
 public static final int STATE_ON=2,STATE_OFF=1;
 public boolean lit=true;
 public int getState(){return lit ? STATE_ON : STATE_OFF;}
}''',
'android.net.ConnectivityManager':'''
public class ConnectivityManager {
 public static class NetworkCallback {public void onAvailable(Network n){} public void onLost(Network n){}}
 public void registerNetworkCallback(NetworkRequest r,NetworkCallback c){}
}''',
'android.net.Network':'public class Network {}',
'android.net.NetworkCapabilities':'''
public class NetworkCapabilities {
 public static final int TRANSPORT_WIFI=1,NET_CAPABILITY_INTERNET=12,NET_CAPABILITY_NOT_RESTRICTED=13;
}''',
'android.net.NetworkRequest':'''
public class NetworkRequest {
 public static class Builder {
  public Builder addTransportType(int x){return this;}
  public Builder addCapability(int x){return this;}
  public Builder removeCapability(int x){return this;}
  public NetworkRequest build(){return new NetworkRequest();}
 }
}''',
'android.net.TetheringManager':'''
public class TetheringManager {public static final String ACTION_TETHER_STATE_CHANGED="tether",EXTRA_ACTIVE_TETHER="active";}''',
'android.os.BatteryManager':'''
public class BatteryManager {
 public static final String ACTION_CHARGING="charging", ACTION_DISCHARGING="discharging";
 public boolean charging;
 public boolean isCharging(){return charging;}
}''',
'android.os.PowerManager':'''
public class PowerManager {
 public static final String ACTION_POWER_SAVE_MODE_CHANGED="power_save";
 public boolean interactive=true;
 public boolean isInteractive(){return interactive;}
 public boolean isPowerSaveMode(){return false;}
}''',
'android.os.Build':'''
public class Build {public static String DEVICE="pdx256_r42", MODEL="XQ-FS72", PRODUCT="lineage_pdx256_r42", MANUFACTURER="Sony";}''',
'android.os.Handler':'''
public class Handler {
 private final Looper looper;
 public Handler(){this(Looper.myLooper());}
 public Handler(Looper looper){this.looper=looper;}
 public Looper getLooper(){return looper;}
 public Message obtainMessage(int w){return obtainMessage(w,0,0);}
 public Message obtainMessage(int w,int a,int b){
    Message m=new Message();
    m.h=this;m.what=w;m.arg1=a;m.arg2=b;
    return m;
 }
 public void handleMessage(Message m){}
 public final boolean post(Runnable r){r.run();return true;}
 public final boolean sendMessage(Message m){handleMessage(m);return true;}
}''',
'android.os.Looper':'public class Looper {static final Looper CURRENT=new Looper();public static Looper myLooper(){return CURRENT;}}',
'android.os.Message':'''
public class Message {public int what,arg1,arg2; public Object obj; Handler h; public void sendToTarget(){h.sendMessage(this);}}''',
'android.os.PersistableBundle':'public class PersistableBundle {public boolean getBoolean(String s){return false;}}',
'android.os.SystemClock':'''
public class SystemClock {public static long now=100000;public static long elapsedRealtime(){return now;}}''',
'android.os.Registrant':'public class Registrant {public Registrant(Handler h,int w,Object o){}}',
'android.os.RegistrantList':'''
public class RegistrantList {public void add(Registrant r){} public void remove(Handler h){} public void notifyResult(Object x){}}''',
'android.provider.Settings':'''
public class Settings {
 public static class Global {
  public static final String NR_NSA_TRACKING_SCREEN_OFF_MODE="nr", AIRPLANE_MODE_ON="airplane_mode_on";
  public static String getString(android.content.ContentResolver r,String k){
    if(!"pdx256_low30_enabled".equals(k))throw new AssertionError("unexpected LOW30 key");
    r.switchReads++;
    if(r.failSwitchRead)throw new SecurityException("preference unavailable");
    return r.raw.get(k);
  }
  public static int getInt(android.content.ContentResolver r,String k,int d){
    if(AIRPLANE_MODE_ON.equals(k)){
       if(r.badRead) throw new IllegalStateException("airplane mode unavailable");
       if(r.malformed)return d;
    } else if (!NR_NSA_TRACKING_SCREEN_OFF_MODE.equals(k)) throw new AssertionError("unexpected setting: "+k);
    return r.values.getOrDefault(k,d);
  }
  public static android.net.Uri getUriFor(String k){return new android.net.Uri(k);}
 }
}''',
'android.telephony.AccessNetworkConstants':'''
public class AccessNetworkConstants {public static class AccessNetworkType {public static final int GERAN=1,UTRAN=2,EUTRAN=3,CDMA2000=4,NGRAN=6;}}''',
'android.telephony.NetworkRegistrationInfo':'public class NetworkRegistrationInfo {public static final int NR_STATE_CONNECTED=3;}',
'android.telephony.TelephonyManager':'public class TelephonyManager {public static final int HAL_SERVICE_NETWORK=4;}',
'android.telephony.ServiceState':'public class ServiceState {public int getNrState(){return 0;}}',
'android.telephony.CarrierConfigManager':'''
public class CarrierConfigManager {
 public static final String KEY_USE_MODEM_DISPLAY_NETWORK_TYPE_BOOL="modem_display";
 public static android.os.PersistableBundle getDefaultConfig(){return new android.os.PersistableBundle();}
 public android.os.PersistableBundle getConfigForSubId(int sub){return getDefaultConfig();}
 public interface CarrierConfigChangeListener {void onCarrierConfigChanged(int s,int i,int c,int d);}
 public void registerCarrierConfigChangeListener(java.util.concurrent.Executor e,CarrierConfigChangeListener l){}
}''',
'android.util.LocalLog':'''
public class LocalLog {public LocalLog(int size){} public void log(String s){} public void dump(java.io.FileDescriptor f,java.io.PrintWriter p,String[] args){}}''',
'com.android.internal.util.IndentingPrintWriter':'''
public class IndentingPrintWriter extends java.io.PrintWriter {
 public IndentingPrintWriter(java.io.PrintWriter p,String tab){super(p);}
 public IndentingPrintWriter increaseIndent(){return this;}
 public IndentingPrintWriter decreaseIndent(){return this;}
}''',
'com.android.telephony.Rlog':'''
public class Rlog {public static int d(String t,String s){return 0;} public static int i(String t,String s){return 0;} public static int w(String t,String s){return 0;}}''',
TELE+'.flags.FeatureFlags':'public interface FeatureFlags {}',
TELE+'.HalVersion':'public class HalVersion {public boolean greaterOrEqual(HalVersion version){return true;}}',
TELE+'.RIL':'public class RIL {public static final HalVersion RADIO_HAL_VERSION_1_5=new HalVersion();}',
TELE+'.PhoneConstants':'public class PhoneConstants {public enum State {IDLE,RINGING,OFFHOOK}}',
TELE+'.PhoneFactory':'''
public class PhoneFactory {public static Phone[] phones; public static Phone[] getPhones(){return phones;}
 public static Phone getPhone(int i){return phones[i];}
}''',
TELE+'.CommandsInterface':'''
public class CommandsInterface {
 public boolean failSend;
 public final java.util.List<Boolean> low=new java.util.ArrayList<>();
 public final java.util.List<Integer> filters=new java.util.ArrayList<>();
 public final java.util.List<Boolean> charging=new java.util.ArrayList<>();
 public final java.util.List<Boolean> save=new java.util.ArrayList<>();
 public void sendDeviceState(int type,boolean on,android.os.Message m){
    if(failSend)throw new IllegalStateException("simulated send failure");
    switch(type){
        case 0->save.add(on);
        case 1->charging.add(on);
        case 2->low.add(on);
        default->throw new AssertionError("unexpected device state");
    }
 }
 public void registerForRilConnected(android.os.Handler h,int w,Object o){}
 public void registerForAvailable(android.os.Handler h,int w,Object o){}
 public void registerForOn(android.os.Handler h,int w,Object o){}
 public void registerForOffOrNotAvailable(android.os.Handler h,int w,Object o){}
 public void getBarringInfo(android.os.Message m){}
 public void setUnsolResponseFilter(int x,android.os.Message m){filters.add(x);}
}''',
TELE+'.Phone':'''
public class Phone extends android.os.Handler {
 public final CommandsInterface mCi=new CommandsInterface();
 public boolean radio=true, emergency,ecm,emergencySms,failRegistration;
 public PhoneConstants.State state=PhoneConstants.State.IDLE;
 public int interval;
 public android.content.Context context;
 private final int id;
 public DeviceStateMonitor monitor;
 public Phone(int i,android.content.Context c){id=i; context=c;}
 public DeviceStateMonitor getDeviceStateMonitor(){return monitor;}
 public android.content.Context getContext(){return context;}
 public int getSubId(){return id+1;}
 public int getPhoneId(){return id;}
 public android.telephony.ServiceState getServiceState(){return new android.telephony.ServiceState();}
 public void notifyDeviceIdleStateChanged(boolean idle){}
 public void setLinkCapacityReportingCriteria(int[] d,int[] u,int type){}
 public void setCellInfoMinInterval(int v){interval=v;}
 public HalVersion getHalVersion(int service){return RIL.RADIO_HAL_VERSION_1_5;}
 public boolean isRadioOn(){return radio;}
 public boolean isInEmergencyCall(){return emergency;}
 public boolean isInEmergencySmsMode(){return emergencySms;}
 public boolean isInEcm(){return ecm;}
 public PhoneConstants.State getState(){return state;}
 private final java.util.Map<android.os.Handler,Integer> handlers=new java.util.HashMap<>();
 public void registerForPreciseCallStateChanged(android.os.Handler h,int what,Object o){
    if(failRegistration)throw new IllegalStateException();
    handlers.put(h,what);
 }
 public int listenerCount(){return handlers.size();}
 public Runnable queuedCall(){
    var copy=java.util.Map.copyOf(handlers);
    return ()->copy.forEach((h,w)->h.obtainMessage(w).sendToTarget());
 }
 public void unregisterForPreciseCallStateChanged(android.os.Handler h){handlers.remove(h);}
 public void call(PhoneConstants.State s){
    state=s;
    queuedCall().run();
 }
}''',
}


def run(source, original=False, java_exe="java"):
    source=Path(source).resolve(strict=True)
    files=[source/'DeviceStateMonitor.java']
    if not original:
        files.append(source/'Pdx256LowDelay.java')
    data=Path(__file__).with_name('Exercise.java')
    if data.is_file():
        java=data.read_bytes()
    else:
        with zipfile.ZipFile(sys.argv[0]) as z:
            java=z.read('host/Exercise.java')
    with tempfile.TemporaryDirectory(prefix='pdx256-dsm-') as td:
        work=Path(td)
        classes=work/'classes'
        classes.mkdir()
        for name,body in STUBS.items():
            pkg,cls=name.rsplit('.',1)
            path=work/(name.replace('.','/')+'.java')
            path.parent.mkdir(parents=True,exist_ok=True)
            path.write_text('package '+pkg+';\n'+body+'\n',encoding='utf-8')
            files.append(path)
        demo=work/'Exercise.java'
        demo.write_bytes(java)
        subprocess.run([str(java_exe),'-XX:TieredStopAtLevel=1','-m','jdk.compiler/com.sun.tools.javac.Main','-d',classes,
                        '-source','17','-target','17','-Xlint:-options','-proc:none','-classpath',classes,'-sourcepath',classes,
                        '-encoding','UTF-8',*files,demo],cwd=work,check=True)
        for mode in (['stock'] if original else ['patched','wrong-device','wrong-model','wrong-product']):
            subprocess.run([str(java_exe),'-cp',classes,TELE+'.Exercise',mode],cwd=work,check=True)

if __name__=='__main__':
    if len(sys.argv)==3 and sys.argv[1]=='--stock':
        run(sys.argv[2], original=True)
    elif len(sys.argv)==2:
        run(sys.argv[1])
    else:
        raise SystemExit('Usage: python3 -IB check.py [--stock] /path/to/com/android/internal/telephony')


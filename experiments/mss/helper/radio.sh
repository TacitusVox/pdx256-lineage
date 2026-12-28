# SPDX-License-Identifier: GPL-2.0-only
# Sourced by the worker. Keep raw dumps inside the pipe. Never evaluate their text.
# Unknown responses reset previous good values. Only slot 0 is a recovery target.
radio() {
    r_sim=UNKNOWN r_other=UNKNOWN r_loaded=unknown r_map=-1 r_default=-1 r_active=-1
    r_voice=x r_data=x r_conn=x r_calls=unknown r_isub_ok=no
    r_summary=$(
        {
            if run_sys dumpsys -t 6 isub; then printf '\n@SUB_OK@\n'; else printf '\n@SUB_FAIL@\n'; fi
            if run_sys dumpsys -t 6 telephony.registry; then printf '\n@REG_OK@\n'; else printf '\n@REG_FAIL@\n'; fi
        } 2>/dev/null | bb awk '
        function id(s) {
            if(length(s)<=9 && s ~ /^(-1|0|[1-9][0-9]*)$/) return s
            badS=1
            return -1
        }
        function sim(s) {
            if(s ~ /^(UNKNOWN|ABSENT|PIN_REQUIRED|PUK_REQUIRED|NETWORK_LOCKED|READY|NOT_READY|PERM_DISABLED|CARD_IO_ERROR|CARD_RESTRICTED|LOADED|PRESENT)$/) return s
            badS=1
            return "UNKNOWN"
        }
        function reg(s,k,   a,v) {
            if(split(s,a,k)!=2) return "x"
            v=a[2]
            if(v !~ /^[0-3]([(][A-Z_]+[)])?([ ,}]|$)/) return "x"
            return substr(v,1,1)
        }
        BEGIN {p=-1}
        /^@SUB_(OK|FAIL)@$/ {ns++; okS=($0=="@SUB_OK@"); next}
        /^@REG_(OK|FAIL)@$/ {nr++; okR=($0=="@REG_OK@"); last=NR; next}
        {sub(/^[ \t]+/,""); sub(/[ \t\r]+$/,"")}
        !ns {
            if(/^Logical SIM slot sub id mapping:$/) next
            if(sub(/^Logical SIM slot 0: subId=/,"")) {nm++; mapped=id($0); next}
            if(sub(/^mSimState\[0\]=/,"")) {n0++; s0=sim($0); next}
            if(sub(/^mSimState\[1\]=/,"")) {n1++; s1=sim($0); next}
            if(sub(/^defaultDataSubId=/,"")) {nd++; def=id($0); next}
            if(sub(/^activeDataSubId=/,"")) {na++; act=id($0); next}
            if(sub(/^areAllSubscriptionsLoaded=/,"")) {nl++; loaded=$0; next}
            # Reject malformed variants even alongside valid fields. No other
            # mapped slot is supported in this single-subscription trial.
            key=tolower($0)
            gsub(/[ \t]/,"",key)
            if(key ~ /^(logicalsimslot|msimstate|defaultdatasubid|activedatasubid|areallsubscriptionsloaded)/) badS=1
            next
        }
        /^local logs:/ {past=1}
        past {next}
        /^Phone Id=/ {
            p=-1
            if($0 !~ /^Phone Id=[01]$/) bad=1
            else {p=substr($0,10,1); blocks[p]++}
            next
        }
        p<0 {next}
        /^mCallState=/ {
            calls[p]++
            if($0=="mCallState=0") idle[p]++
            if($0 ~ /^mCallState=[12]$/) busy=1
        }
        p==0 && /^mServiceState=/ {
            nreg++
            voice=reg($0,"mVoiceRegState=")
            data=reg($0,"mDataRegState=")
        }
        p==0 && /^mDataConnectionState=/ {
            nc++
            sub(/^mDataConnectionState=/,"")
            conn=($0 ~ /^(-1|[0-5])$/ ? $0 : "x")
        }
        END {
            if(ns!=1 || nr!=1 || last!=NR) exit 1
            s=okS
            valid=s && !badS && n0==1 && n1==1 && nd==1 && na==1 && nm<=1
            if(nl>1 || (nl==1 && loaded!~/^(true|false)$/)) valid=0
            r=okR && !bad && blocks[0]==1 && blocks[1]==1
            c="unknown"
            if(r && calls[0]==1 && calls[1]==1 && idle[0]==1 && idle[1]==1) c="idle"
            if(okR && busy) c="busy"
            print (s && n0==1?s0:"UNKNOWN"), (s && n1==1?s1:"UNKNOWN"), \
                  (s && nl==1 && loaded~/^(true|false)$/?loaded:"unknown"), \
                  (s && nm==1?mapped:-1), (s && nd==1?def:-1), (s && na==1?act:-1), \
                  (r && nreg==1?voice:"x"), (r && nreg==1?data:"x"), (r && nc==1?conn:"x"), c, (valid?"yes":"no")
        }' 2>/dev/null
    ) || return 0
    # awk emits only the fixed tokens above, regardless of the raw fields.
    set -- $r_summary
    [ "$#" = 11 ] || return 0
    r_sim=$1 r_other=$2 r_loaded=$3 r_map=$4 r_default=$5 r_active=$6
    r_voice=$7 r_data=$8 r_conn=$9 r_calls=${10} r_isub_ok=${11}
    return 0
}

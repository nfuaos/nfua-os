/* tests/setmon.c — setmon NAME X Y W H [output]: add a RandR 1.5 monitor on a HIDDEN test display (refuses :0-:99).
 * The X server drops a client-made monitor when its client goes, so with SETMON_HOLD=1 it prints
 * "ready" and stays connected until killed. Used by tests/multimon.sh. */
#include <X11/Xlib.h>
#include <X11/extensions/Xrandr.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
int main(int c, char **v){ if(c<6)return 2;
 const char *dn=getenv("DISPLAY"); if(!dn||!*dn||atoi(dn[0]==':'?dn+1:strchr(dn,':')?strchr(dn,':')+1:"0")<100){fprintf(stderr,"setmon: hidden test displays (:100+) only\n");return 1;}
 Display*d=XOpenDisplay(0); if(!d)return 1; Window r=DefaultRootWindow(d);
 int no=0; RROutput o=0;
 if(c>6){ XRRScreenResources*res=XRRGetScreenResources(d,r); for(int i=0;i<res->noutput;i++){XRROutputInfo*oi=XRRGetOutputInfo(d,res,res->outputs[i]); if(!strcmp(oi->name,v[6])){o=res->outputs[i];no=1;} XRRFreeOutputInfo(oi);} if(!no){fprintf(stderr,"no output %s\n",v[6]);return 1;} }
 XRRMonitorInfo*m=XRRAllocateMonitor(d,no); m->name=XInternAtom(d,v[1],0); m->x=atoi(v[2]); m->y=atoi(v[3]); m->width=atoi(v[4]); m->height=atoi(v[5]);
 m->mwidth=m->width*254/960; m->mheight=m->height*254/960; m->primary=no; if(no)m->outputs[0]=o;
 XRRSetMonitor(d,r,m); XSync(d,0); if(getenv("SETMON_HOLD")){puts("ready");fflush(stdout);pause();} XCloseDisplay(d); return 0; }

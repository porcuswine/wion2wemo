#pragma once
#include <Arduino.h>
#include <algorithm>
#include <ESP8266WiFi.h>
#include <ESP8266WebServer.h>
#include <bearssl/bearssl_hash.h>
#include "restore_secrets.h"
extern "C" {
#include "eboot_command.h"
extern char _irom0_text_start;
}
namespace wion_restore {
ESP8266WebServer server(80);
alignas(4) uint8_t boot[4096],tail[16384],sector[4096];
br_sha256_context input_hash;
uint32_t received=0,used=0,sector_base=0,reboot_at=0;
String backup_hash,failure;
bool backup_complete=false,staged=false,upload_ok=false;
String hex_hash(const uint8_t *d){
 static const char h[]="0123456789abcdef";String out;out.reserve(64);
 for(unsigned i=0;i<32;i++){out+=h[d[i]>>4];out+=h[d[i]&15];}return out;
}
bool auth(){if(server.header("X-Restore-Key")==RESTORE_KEY)return true;server.send(401,"text/plain","authentication required");return false;}
bool bounds(){
 uintptr_t address=reinterpret_cast<uintptr_t>(&_irom0_text_start);
 uint32_t f0=*reinterpret_cast<volatile uint32_t*>(0x3ff00050),f2=*reinterpret_cast<volatile uint32_t*>(0x3ff00058);
 return !(f0&16U)&&!(f2&(1U<<16))&&ESP.getFlashChipRealSize()==0x100000&&
  address>=0x40201000&&address<0x4027c000&&ESP.getSketchSize()<=0x7b000&&WiFi.macAddress()==RESTORE_MAC;
}
String candidate_hash(){
 br_sha256_context h;br_sha256_init(&h);
 br_sha256_update(&h,boot,4096);
 memset(sector,255,4096);
 for(uint32_t p=0x1000;p<0x7c000;p+=4096){br_sha256_update(&h,sector,4096);yield();}
 for(uint32_t p=0x7c000;p<0xfc000;p+=4096){
  if(!ESP.flashRead(p,reinterpret_cast<uint32_t*>(sector),4096))return "";
  br_sha256_update(&h,sector,4096);yield();
 }
 br_sha256_update(&h,tail,16384);uint8_t d[32];br_sha256_out(&h,d);return hex_hash(d);
}
void info(){
 if(!auth())return;
 server.send(200,"application/json",String("{\"restorer\":\"wion-stock-restore-v1\",\"station_mac\":\"")+WiFi.macAddress()+
 "\",\"ip\":\""+WiFi.localIP().toString()+"\",\"bounds_ok\":"+(bounds()?"true":"false")+
 ",\"backup_complete\":"+(backup_complete?"true":"false")+",\"backup_sha256\":\""+backup_hash+
 "\",\"staged\":"+(staged?"true":"false")+",\"received\":"+String(received)+"}");
}
void backup(){
 if(!auth())return;
 if(!bounds()||staged||received){server.send(409,"text/plain","backup state rejected");return;}
 backup_complete=false;backup_hash="";br_sha256_context h;br_sha256_init(&h);
 server.setContentLength(0x100000);server.send(200,"application/octet-stream","");WiFiClient client=server.client();
 for(uint32_t p=0;p<0x100000;p+=4096){
  if(!ESP.flashRead(p,reinterpret_cast<uint32_t*>(sector),4096)){client.stop();return;}
  br_sha256_update(&h,sector,4096);uint32_t sent=0;
  while(sent<4096){size_t n=client.write(sector+sent,4096-sent);if(!n){client.stop();return;}sent+=n;yield();}yield();
 }
 uint8_t d[32];br_sha256_out(&h,d);backup_hash=hex_hash(d);backup_complete=true;
}
bool flush(){
 if(sector_base==0)memcpy(boot,sector,4096);
 else if(sector_base<0x7c000){
  for(unsigned i=0;i<4096;i++)if(sector[i]!=255){failure="active application range not erased in candidate";return false;}
 }else if(sector_base<0xfc000){
  if(!ESP.flashEraseSector(sector_base/4096)||!ESP.flashWrite(sector_base,reinterpret_cast<uint32_t*>(sector),4096)){
   failure="stock payload write";return false;
  }
 }else memcpy(tail+sector_base-0xfc000,sector,4096);
 sector_base+=4096;used=0;return true;
}
void upload(){
 if(server.header("X-Restore-Key")!=RESTORE_KEY)return;
 HTTPUpload &u=server.upload();
 if(u.status==UPLOAD_FILE_START){
  failure="";upload_ok=false;
  if(!bounds()||!backup_complete||staged||received||server.header("X-Candidate-SHA256")!=RESTORE_CANDIDATE_SHA){failure="stage prerequisites";return;}
  received=used=sector_base=0;br_sha256_init(&input_hash);upload_ok=true;
 }else if(u.status==UPLOAD_FILE_WRITE){
  if(!upload_ok)return;
  if(u.currentSize>0x100000-received){failure="oversize";upload_ok=false;return;}
  br_sha256_update(&input_hash,u.buf,u.currentSize);received+=u.currentSize;
  uint32_t offset=0;
  while(offset<u.currentSize){uint32_t n=std::min(uint32_t(u.currentSize-offset),4096-used);
   memcpy(sector+used,u.buf+offset,n);used+=n;offset+=n;
   if(used==4096&&!flush()){upload_ok=false;return;}
  }
 }else if(u.status==UPLOAD_FILE_END){
  if(!upload_ok)return;
  if(received!=0x100000||u.totalSize!=0x100000||used){failure="incomplete candidate";upload_ok=false;return;}
  uint8_t d[32];br_sha256_out(&input_hash,d);
  if(hex_hash(d)!=RESTORE_CANDIDATE_SHA||candidate_hash()!=RESTORE_CANDIDATE_SHA){failure="candidate digest";upload_ok=false;return;}
  staged=true;
 }else if(u.status==UPLOAD_FILE_ABORTED){upload_ok=false;failure="aborted";}
}
void commit(){
 if(!auth())return;
 if(!staged||!backup_complete||!bounds()||server.header("X-Backup-SHA256")!=backup_hash||candidate_hash()!=RESTORE_CANDIDATE_SHA){server.send(409,"text/plain","commit prerequisites");return;}
 reboot_at=millis()+1500;server.send(200,"text/plain","stock restore armed; verify factory firmware after reboot");
}
bool write_checked(uint32_t address,const uint8_t *data){
 if(!ESP.flashEraseSector(address/4096)||!ESP.flashWrite(address,reinterpret_cast<const uint32_t*>(data),4096)||
    !ESP.flashRead(address,reinterpret_cast<uint32_t*>(sector),4096))return false;
 return !memcmp(sector,data,4096);
}
void restore_now(){
 reboot_at=0;WiFi.persistent(false);WiFi.mode(WIFI_OFF);eboot_command_clear();
 for(uint32_t p=0xfc000;p<0x100000;p+=4096)if(!write_checked(p,tail+p-0xfc000)){failure="tail commit failed";return;}
 // Boot sector is the final flash write, after stock code and all metadata verify.
 if(!write_checked(0,boot)){failure="boot commit failed";return;}
 ESP.restart();
}
void setup(){
 pinMode(15,OUTPUT);digitalWrite(15,LOW);
 server.collectHeaders("X-Restore-Key","X-Candidate-SHA256","X-Backup-SHA256");
 server.on("/info",HTTP_GET,info);server.on("/backup",HTTP_GET,backup);
 server.on("/stage",HTTP_POST,[]{if(!auth())return;server.send(staged?200:409,"text/plain",staged?"stock payload staged and verified":failure);},upload);
 server.on("/commit",HTTP_POST,commit);server.begin();
}
void loop(){if(reboot_at&&int32_t(millis()-reboot_at)>=0){restore_now();return;}server.handleClient();}
}

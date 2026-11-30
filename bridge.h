#pragma once
#include <Arduino.h>
#include <algorithm>
#include <ESP8266WiFi.h>
#include <ESP8266WebServer.h>
#include <bearssl/bearssl_hash.h>
#include "bridge_secrets.h"
#include "device_discovery.h"
extern "C" {
#include "user_interface.h"
#include "eboot_command.h"
extern char _irom0_text_start;
}
namespace wion_bridge {
ESP8266WebServer server(80);
alignas(4) uint8_t sector[4096], boot_sector[4096];
br_sha256_context upload_hash;
uint32_t active_base=0, stage_base=0, expected_size=0, received=0, written=0, used=0, reboot_at=0;
String expected_hash, backup_hash, failure;
bool backup_complete=false, stage_ready=false, upload_ok=false;
String hex_digest(const uint8_t *d) {
  static const char h[]="0123456789abcdef"; String out;out.reserve(64);
  for(unsigned i=0;i<32;i++){out+=h[d[i]>>4];out+=h[d[i]&15];}return out;
}
bool authorized(){return server.header("X-Wion-Key")==WION_BRIDGE_KEY;}
bool auth(){if(authorized())return true;server.send(401,"text/plain","authentication required");return false;}
bool bounds_ok(){
 return ESP.getFlashChipRealSize()==0x100000 &&
  (active_base==0x1000 || active_base==0x81000) &&
  stage_base==(active_base==0x1000?0x81000:0x1000);
}
String flash_sha(uint32_t start,uint32_t size){
 br_sha256_context h;br_sha256_init(&h);
 for(uint32_t off=0;off<size;off+=4096){
  uint32_t n=std::min(uint32_t(4096),size-off);
  if(!ESP.flashRead(start+off,reinterpret_cast<uint32_t*>(sector),(n+3)&~3U))return "";
  br_sha256_update(&h,sector,n);yield();
 }
 uint8_t d[32];br_sha256_out(&h,d);return hex_digest(d);
}
void info(){
 if(!auth())return;
 uint32_t f0=*reinterpret_cast<volatile uint32_t*>(0x3ff00050);
 uint32_t f2=*reinterpret_cast<volatile uint32_t*>(0x3ff00058);
 bool embedded=(f0&16U)||(f2&(1U<<16));
 String b="{\"bridge\":\"wion-20261128-v1\",\"chip\":\"";
 b+=(embedded?"ESP8285":"ESP8266EX");b+="\",\"chip_id\":"+String(ESP.getChipId());
 b+=",\"flash_id\":"+String(ESP.getFlashChipId())+",\"flash_bytes\":"+String(ESP.getFlashChipRealSize());
 b+=",\"station_mac\":\""+WiFi.macAddress()+"\",\"ip\":\""+WiFi.localIP().toString()+"\"";
 b+=",\"active_base\":"+String(active_base)+",\"stage_base\":"+String(stage_base);
 b+=",\"backup_complete\":"+String(backup_complete?"true":"false");
 b+=",\"stage_ready\":"+String(stage_ready?"true":"false");
 b+=",\"expected_size\":"+String(expected_size)+",\"received\":"+String(received);
 b+=",\"backup_sha256\":\""+backup_hash+"\",\"stage_sha256\":\""+expected_hash+"\"}";
 server.send(200,"application/json",b);
}
void backup(){
 if(!auth())return;
 if(!bounds_ok()||stage_ready){server.send(409,"text/plain","layout or state rejected");return;}
 backup_complete=false;backup_hash="";
 br_sha256_context h;br_sha256_init(&h);
 server.setContentLength(0x100000);server.send(200,"application/octet-stream","");
 WiFiClient client=server.client();
 for(uint32_t off=0;off<0x100000;off+=4096){
  if(!ESP.flashRead(off,reinterpret_cast<uint32_t*>(sector),4096)){client.stop();return;}
  br_sha256_update(&h,sector,4096);
  uint32_t sent=0;
  while(sent<4096){size_t n=client.write(sector+sent,4096-sent);if(!n){client.stop();return;}sent+=n;yield();}
  yield();
 }
 uint8_t d[32];br_sha256_out(&h,d);backup_hash=hex_digest(d);backup_complete=true;
}
bool flush_sector(){
 if(written+4096>0x7b000){failure="slot bounds";return false;}
 if(written==0){if(sector[0]!=0xe9){failure="boot image magic";return false;}memcpy(boot_sector,sector,4096);}
 if(written==4096 && sector[0]!=0xe9){failure="application image magic";return false;}
 uint32_t addr=stage_base+written;
 if(!ESP.flashEraseSector(addr/4096)||!ESP.flashWrite(addr,reinterpret_cast<uint32_t*>(sector),4096)){
  failure="stage flash write";return false;
 }
 written+=4096;used=0;memset(sector,0xff,4096);yield();return true;
}
void upload(){
 if(!authorized())return;
 HTTPUpload &u=server.upload();
 if(u.status==UPLOAD_FILE_START){
  stage_ready=false;upload_ok=false;failure="";received=written=used=0;
  expected_size=server.header("X-Image-Size").toInt();
  expected_hash=server.header("X-Image-SHA256");expected_hash.toLowerCase();
  if(!backup_complete||!bounds_ok()){failure="backup or layout";return;}
  if(expected_size<8192||expected_size>0x7b000||expected_hash.length()!=64){failure="image metadata";return;}
  for(unsigned i=0;i<64;i++)if(!isxdigit(expected_hash[i])){failure="image hash";return;}
  br_sha256_init(&upload_hash);memset(sector,0xff,4096);upload_ok=true;
 }else if(u.status==UPLOAD_FILE_WRITE){
  if(!upload_ok)return;
  if(u.currentSize>expected_size-received){upload_ok=false;failure="image overrun";return;}
  br_sha256_update(&upload_hash,u.buf,u.currentSize);received+=u.currentSize;
  uint32_t off=0;
  while(off<u.currentSize){
   uint32_t n=std::min(uint32_t(u.currentSize-off),4096-used);
   memcpy(sector+used,u.buf+off,n);used+=n;off+=n;
   if(used==4096&&!flush_sector()){upload_ok=false;return;}
  }
 }else if(u.status==UPLOAD_FILE_END){
  if(!upload_ok)return;
  if(received!=expected_size||u.totalSize!=expected_size){upload_ok=false;failure="incomplete image";return;}
  if(used&&!flush_sector()){upload_ok=false;return;}
  uint8_t d[32];br_sha256_out(&upload_hash,d);
  if(hex_digest(d)!=expected_hash||flash_sha(stage_base,expected_size)!=expected_hash){
   upload_ok=false;failure="image digest";return;
  }
  stage_ready=true;
 }else if(u.status==UPLOAD_FILE_ABORTED){upload_ok=false;stage_ready=false;failure="upload aborted";}
}
void write_copy_command(){
 eboot_command c{};c.action=ACTION_COPY_RAW;c.args[0]=stage_base;c.args[1]=0;c.args[2]=expected_size;
 eboot_command_write(&c);
}
void commit(){
 if(!auth())return;
 if(!stage_ready||!backup_complete||!bounds_ok()||server.header("X-Backup-SHA256")!=backup_hash||
  flash_sha(stage_base,expected_size)!=expected_hash){server.send(409,"text/plain","commit prerequisites");return;}
 if(!ESP.flashRead(stage_base,reinterpret_cast<uint32_t*>(boot_sector),4096)||boot_sector[0]!=0xe9){
  server.send(500,"text/plain","boot read");return;
 }
 write_copy_command();
 if(!ESP.flashEraseSector(0)||!ESP.flashWrite(0,reinterpret_cast<uint32_t*>(boot_sector),4096)||
  !ESP.flashRead(0,reinterpret_cast<uint32_t*>(sector),4096)||memcmp(sector,boot_sector,4096)){
  server.send(500,"text/plain","boot write");return;
 }
 stage_ready=false;reboot_at=millis()+1000;
 server.send(200,"text/plain","boot committed; staged copy will run on reset");
}
void setup(){
 uintptr_t irom=reinterpret_cast<uintptr_t>(&_irom0_text_start);
 active_base=(uint32_t(irom-0x40200000)&~0x7ffffU)+0x1000;
 stage_base=active_base==0x1000?0x81000:0x1000;
 server.collectHeaders("X-Wion-Key","X-Image-Size","X-Image-SHA256","X-Backup-SHA256");
 server.on("/info",HTTP_GET,info);server.on("/backup",HTTP_GET,backup);
 server.on("/stage",HTTP_POST,[]{if(!auth())return;server.send(stage_ready?200:400,"text/plain",stage_ready?"staged and verified":failure);},upload);
 server.on("/commit",HTTP_POST,commit);server.begin();
}
void loop(){
 if(reboot_at&&int32_t(millis()-reboot_at)>=0){write_copy_command();ESP.restart();return;}
 server.handleClient();wion_discovery::poll("loader",WION_BRIDGE_KEY);
}
}

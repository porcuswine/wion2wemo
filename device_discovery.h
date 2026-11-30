#pragma once
#include <Arduino.h>
#include <ESP8266WiFi.h>
#include <WiFiUdp.h>
#include <bearssl/bearssl_hash.h>
#include <bearssl/bearssl_hmac.h>
namespace wion_discovery {
WiFiUDP udp;bool bound=false;IPAddress bound_ip;
void poll(const char *role,const char *key){
 if(WiFi.status()!=WL_CONNECTED){if(bound)udp.stop();bound=false;return;}
 if(!bound||bound_ip!=WiFi.localIP()){udp.stop();bound=udp.begin(49193);bound_ip=WiFi.localIP();}
 int size=udp.parsePacket();if(size<=0)return;
 char request[80];int n=udp.read(request,79);if(n<0)return;request[n]=0;
 if(size!=46||n!=46||memcmp(request,"WION_DISCOVER ",14))return;
 for(unsigned i=14;i<46;i++)if(!isxdigit(request[i]))return;
 String nonce=request+14,mac=WiFi.macAddress(),ip=WiFi.localIP().toString();
 String message=nonce+"|"+role+"|"+mac+"|"+ip;
 br_hmac_key_context key_context;br_hmac_context hash;
 br_hmac_key_init(&key_context,&br_sha256_vtable,key,strlen(key));br_hmac_init(&hash,&key_context,0);
 br_hmac_update(&hash,message.c_str(),message.length());uint8_t digest[32];br_hmac_out(&hash,digest);
 static const char hex[]="0123456789abcdef";String signature;signature.reserve(64);
 for(unsigned i=0;i<32;i++){signature+=hex[digest[i]>>4];signature+=hex[digest[i]&15];}
 String response="{\"kind\":\"wion-discovery-v1\",\"role\":\""+String(role)+"\",\"nonce\":\""+nonce+
 "\",\"station_mac\":\""+mac+"\",\"ip\":\""+ip+"\",\"signature\":\""+signature+"\"}";
 udp.beginPacket(udp.remoteIP(),udp.remotePort());udp.write(reinterpret_cast<const uint8_t*>(response.c_str()),response.length());udp.endPacket();
}
}

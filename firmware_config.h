#pragma once
#include <Arduino.h>
#include <ESP8266WiFi.h>
extern "C" {
#include "user_interface.h"
}
namespace wion_config {
struct __attribute__((packed, aligned(4))) Config {
 uint8_t magic[16]; uint32_t version, size, crc;
 uint8_t mac[6], model, reserved;
 char hostname[32], ssid[33], password[64], friendly[32], key[33], web[33], recovery_ap[33], recovery_password[33];
 uint8_t padding[3];
};
static_assert(sizeof(Config)==332,"configuration layout changed");
volatile Config value __attribute__((used)) = {
 {0x57,0x49,0x4f,0x4e,0x43,0x46,0x47,0x76,0x31,0x5f,0x53,0x4c,0x4f,0x54,0x21,0x21},1,332,0,
 {0},0,0,{0},{0},{0},{0},{0},{0},{0},{0},{0}
};
const char *text(const volatile char *s){return const_cast<const char *>(s);}
bool valid(){
 if(value.version!=1||value.size!=sizeof(Config)||(value.model!=1&&value.model!=2))return false;
 const volatile uint8_t *p=reinterpret_cast<const volatile uint8_t *>(&value);
 uint32_t crc=0xffffffffU;
 for(unsigned i=0;i<sizeof(Config);i++){
  crc^=(i>=24&&i<28)?0:p[i];
  for(unsigned b=0;b<8;b++)crc=(crc>>1)^((crc&1)?0xedb88320U:0);
 }
 if((crc^0xffffffffU)!=value.crc)return false;
 const char *fields[]={text(value.hostname),text(value.ssid),text(value.password),text(value.friendly),text(value.key),text(value.web),text(value.recovery_ap),text(value.recovery_password)};
 const unsigned sizes[]={32,33,64,32,33,33,33,33};
 for(unsigned i=0;i<8;i++)if(!fields[i][0]||!memchr(fields[i],0,sizes[i]))return false;
 if(strlen(fields[2])<8||strlen(fields[4])!=32||strlen(fields[5])!=32||strlen(fields[7])<8)return false;
 return !(value.mac[0]&1);
}
void require_valid(){
 if(valid())return;
 digitalWrite(15,LOW);pinMode(15,OUTPUT);WiFi.mode(WIFI_OFF);
 for(;;)delay(1000);
}
void preserve_mac(){
 require_valid();uint8_t address[6];for(unsigned i=0;i<6;i++)address[i]=value.mac[i];
 if(!wifi_set_macaddr(STATION_IF,address)){
  digitalWrite(15,LOW);pinMode(15,OUTPUT);WiFi.mode(WIFI_OFF);for(;;)delay(1000);
 }
}
}

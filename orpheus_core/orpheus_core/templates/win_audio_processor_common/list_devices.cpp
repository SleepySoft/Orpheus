#include "audio_host.h"
#include <iostream>
int main(){
    app::AudioHost host;std::string e;std::vector<app::Device> devices;
    for(bool capture:{true,false}){
        if(!host.enumerate(capture,false,devices,e)){std::cerr<<e<<"\n";return 1;}
        std::cout<<(capture?"Capture: ":"Playback: ")<<devices.size()<<"\n";
        for(auto& d:devices)std::cout<<d.name<<"\n";
    }
    return 0;
}

#pragma once
#include "orpheus_runtime/runtime_tuning.h"
#include <cstdio>
#include <fstream>
#include <iostream>
#include <string>
namespace orpheus {
inline bool write_tuning_receipt(const std::string& path,const std::string& status,const std::string& report){
    if(path.empty())return true;
    const std::string temp=path+".tmp";
    {std::ifstream old(path,std::ios::binary),stale(temp,std::ios::binary);
     if(old||stale){std::cerr<<"TUNING receipt path already exists"<<std::endl;return false;}}
    std::ofstream out(temp,std::ios::binary|std::ios::trunc);
    if(!out){std::cerr<<"TUNING receipt open failed"<<std::endl;return false;}
    out<<status<<"\n"<<report<<"\n";out.close();
    if(!out||std::rename(temp.c_str(),path.c_str())!=0){
        std::remove(temp.c_str());std::cerr<<"TUNING receipt publish failed"<<std::endl;return false;
    }
    return true;
}
// Caller owns the Runtime, before processing or after completed process thread joined/quiesced.
inline bool try_tuning_snapshot(Runtime& runtime,const std::string& plan,const std::string& path,
                                const std::string& category,const char* moment){
    std::string report,error;
    const bool ok=startup_tuning(runtime,plan,"",{},path,category,report,error);
    std::cerr<<"TUNING "<<moment<<" snapshot "<<(ok?report:error)<<std::endl;
    return ok;
}
}

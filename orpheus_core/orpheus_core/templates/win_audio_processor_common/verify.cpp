#include "verify_model.h"
#include <iostream>
int main(int argc,char** argv){
    if(argc!=2){std::cerr<<"usage: orpheus_app_verify profiles.ophtune\n";return 2;}
    app::Bundle b;std::string e;
    if(!app::read_bundle(argv[1],b,e)){std::cerr<<e<<"\n";return 1;}
    return app::verify_model(b,std::cout);
}

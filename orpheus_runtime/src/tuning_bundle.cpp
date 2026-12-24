#include "orpheus_runtime/tuning_bundle.h"
#include <algorithm>
#include <cmath>
#include <cstring>
#include <limits>
#include <locale>
#include <sstream>
#include <map>
#include <set>
#include <stdexcept>
#include <utility>

namespace orpheus_runtime {
namespace tuning {
namespace {
static const std::size_t kMaxPayload = 64u * 1024u * 1024u;
static const std::size_t kMaxString = 1024u * 1024u;
static const std::size_t kMaxEntries = 65536u;
static void require(bool ok, const char* message) {
    if (!ok) throw std::runtime_error(message);
}
static bool valid_utf8(const std::string& s) {
    for (std::size_t i=0; i<s.size();) {
        unsigned first=static_cast<unsigned char>(s[i++]);
        if (first<0x80) continue;
        unsigned n=0, cp=0, minimum=0;
        if (first>=0xc2 && first<=0xdf) {n=1; cp=first&31; minimum=0x80;}
        else if (first>=0xe0 && first<=0xef) {n=2; cp=first&15; minimum=0x800;}
        else if (first>=0xf0 && first<=0xf4) {n=3; cp=first&7; minimum=0x10000;}
        else return false;
        if (s.size()-i<n) return false;
        while(n--) {
            unsigned next=static_cast<unsigned char>(s[i++]);
            if ((next&0xc0)!=0x80) return false;
            cp=(cp<<6)|(next&63);
        }
        if(cp<minimum || cp>0x10ffff || (cp>=0xd800 && cp<=0xdfff)) return false;
    }
    return true;
}
struct Reader {
    const std::uint8_t* data;
    std::size_t size, pos;
    std::uint64_t le(std::size_t n) {
        require(n<=size-pos, "truncated bundle");
        std::uint64_t x=0;
        for (std::size_t i=0;i<n;++i) x|=std::uint64_t(data[pos++])<<(8*i);
        return x;
    }
    std::string str(bool nonempty=true) {
        const auto n=le(4);
        require(n<=kMaxString && n<=size-pos, "invalid string length");
        require(!nonempty || n!=0, "empty identifier");
        std::string s(reinterpret_cast<const char*>(data+pos),static_cast<std::size_t>(n));
        pos+=static_cast<std::size_t>(n);
        require(valid_utf8(s), "invalid UTF-8");
        require(s.find(char(0))==std::string::npos,"NUL in string");
        return s;
    }
    Fingerprint fingerprint() {
        Fingerprint f;
        require(f.size()<=size-pos,"truncated fingerprint");
        std::copy(data+pos,data+pos+f.size(),f.begin()); pos+=f.size(); return f;
    }
};
// Metadata remains source JSON. Validate syntax with bounded recursion; no JSON dependency.
struct Json {
    const std::string& s; std::size_t p;
    void ws(){while(p<s.size()&&(s[p]==' '||s[p]=='\t'||s[p]=='\r'||s[p]=='\n')) ++p;}
    bool take(char c){ws(); if(p<s.size()&&s[p]==c){++p;return true;}return false;}
    void expect(char c){require(take(c),"invalid metadata JSON");}
    unsigned hex4(){
        unsigned x=0;
        for(unsigned i=0;i<4;++i){
            require(p<s.size(),"truncated JSON escape"); char c=s[p++]; unsigned n;
            if(c>='0'&&c<='9')n=c-'0';else if(c>='a'&&c<='f')n=c-'a'+10;
            else if(c>='A'&&c<='F')n=c-'A'+10;else throw std::runtime_error("invalid JSON escape");
            x=(x<<4)|n;
        }
        return x;
    }
    static void append_utf8(std::string& out,unsigned x){
        if(x<0x80)out.push_back(static_cast<char>(x));
        else if(x<0x800){out.push_back(static_cast<char>(0xc0|(x>>6)));out.push_back(static_cast<char>(0x80|(x&63)));}
        else if(x<0x10000){out.push_back(static_cast<char>(0xe0|(x>>12)));out.push_back(static_cast<char>(0x80|((x>>6)&63)));out.push_back(static_cast<char>(0x80|(x&63)));}
        else{out.push_back(static_cast<char>(0xf0|(x>>18)));out.push_back(static_cast<char>(0x80|((x>>12)&63)));out.push_back(static_cast<char>(0x80|((x>>6)&63)));out.push_back(static_cast<char>(0x80|(x&63)));}
    }
    std::string string(){
        std::string out;
        expect('"');
        while(p<s.size()){
            unsigned char c=static_cast<unsigned char>(s[p++]);
            if(c=='"')return out;
            require(c>=0x20,"invalid JSON control");
            if(c=='\\'){
                require(p<s.size(),"truncated JSON escape");char esc=s[p++];
                if(esc=='u'){
                    unsigned x=hex4();
                    if(x>=0xd800&&x<=0xdbff){
                        require(s.size()-p>=2&&s[p]=='\\'&&s[p+1]=='u',"invalid JSON surrogate");
                        p+=2; const auto y=hex4(); require(y>=0xdc00&&y<=0xdfff,"invalid JSON surrogate"); x=0x10000+((x-0xd800)<<10)+(y-0xdc00);
                    }else require(!(x>=0xdc00&&x<=0xdfff),"invalid JSON surrogate");
                    append_utf8(out,x);
                }else {require(esc=='"'||esc=='\\'||esc=='/'||esc=='b'||esc=='f'||esc=='n'||esc=='r'||esc=='t',"invalid JSON escape");
                    switch(esc){case 'b':out.push_back('\b');break;case 'f':out.push_back('\f');break;case 'n':out.push_back('\n');break;case 'r':out.push_back('\r');break;case 't':out.push_back('\t');break;default:out.push_back(esc);}
                }
            }else out.push_back(static_cast<char>(c));
        }
        throw std::runtime_error("unterminated JSON string");
    }
    bool digit(){return p<s.size()&&s[p]>='0'&&s[p]<='9';}
    void digits(){require(digit(),"invalid JSON number");while(digit())++p;}
    void number(){
        ws();const auto begin=p;bool real=false;if(p<s.size()&&s[p]=='-')++p;
        if(p<s.size()&&s[p]=='0')++p;else digits();
        if(p<s.size()&&s[p]=='.'){real=true;++p;digits();}
        if(p<s.size()&&(s[p]=='e'||s[p]=='E')){real=true;++p;if(p<s.size()&&(s[p]=='+'||s[p]=='-'))++p;digits();}
        if(real){std::istringstream in(s.substr(begin,p-begin));in.imbue(std::locale::classic());double x=0;in>>x;require(!in.fail()&&std::isfinite(x),"nonfinite JSON number");}
    }
    void literal(const char* word){const auto n=std::strlen(word); require(s.compare(p,n,word)==0,"invalid JSON literal"); p+=n;}
    void value(unsigned depth){
        ws();require(depth<=64 && p<s.size(),"invalid JSON depth or value");
        if(s[p]=='{')object(depth);
        else if(s[p]=='['){++p;if(take(']'))return;do{value(depth+1);}while(take(','));expect(']');}
        else if(s[p]=='"')string();
        else if(s[p]=='t')literal("true");
        else if(s[p]=='f')literal("false");
        else if(s[p]=='n')literal("null");
        else number();
    }
    void object(unsigned depth){
        expect('{');if(take('}'))return;
        std::set<std::string> keys;
        do{require(keys.insert(string()).second,"duplicate metadata property");expect(':');value(depth+1);}while(take(','));
        expect('}');
    }
    void check(){object(0);ws();require(p==s.size(),"trailing metadata JSON");}
};
std::uint32_t crc32(const std::uint8_t* data,std::size_t size){
    std::uint32_t crc=0xffffffffu;
    for(std::size_t i=0;i<size;++i){crc^=data[i];for(unsigned j=0;j<8;++j)crc=(crc>>1)^(0xedb88320u & (0u-(crc&1u)));}
    return crc^0xffffffffu;
}
using Target=std::pair<std::vector<std::string>,std::string>;
Target target(const Entry& e){return Target(e.path,e.slot);}
std::size_t width(DType d){
    switch(d){
    case DType::F32:case DType::I32:case DType::U32:return 4;
    case DType::F64:case DType::I64:case DType::U64:return 8;
    case DType::Bool:return 1;
    }
    throw std::runtime_error("unknown dtype");
}
void validate_bits(DType type,std::uint64_t x){
    static_assert(sizeof(float)==4 && sizeof(double)==8 && std::numeric_limits<float>::is_iec559 && std::numeric_limits<double>::is_iec559,"IEEE floats required");
    if(type==DType::F32) require((x&0x7f800000u)!=0x7f800000u,"non-finite f32");
    if(type==DType::F64) require((x&UINT64_C(0x7ff0000000000000))!=UINT64_C(0x7ff0000000000000),"non-finite f64");
    if(type==DType::Bool) require(x<=1,"invalid bool");
}
} // namespace
std::uint64_t Entry::element_bits(std::size_t index) const {
    const auto bytes=width(dtype);
    require(index<count&&index<packed.size()/bytes,"element index out of range");
    std::uint64_t v=0;
    for(std::size_t j=0;j<bytes;++j)v|=std::uint64_t(packed[index*bytes+j])<<(8*j);
    return v;
}
bool decode(const std::uint8_t* data,std::size_t size,Bundle& output,std::string& error){
    try{
        require(data && size>=20,"truncated header");
        require(std::memcmp(data,"ORPHTUNE",8)==0,"bad magic");
        Reader r{data,size,8};
        require(r.le(2)==1,"unsupported version");require(r.le(2)==0,"unsupported header flags");
        const auto length=r.le(4);const auto crc=r.le(4);
        require(length<=kMaxPayload && length==size-r.pos,"invalid payload length");
        require(crc==crc32(data+r.pos,static_cast<std::size_t>(length)),"CRC mismatch");
        Reader p{data+r.pos,static_cast<std::size_t>(length),0};
        Bundle result{};result.graph=p.fingerprint();
        const auto flags=p.le(1);require((flags&~3u)==0,"unsupported fingerprint flags");
        result.has_plan=(flags&1)!=0;result.has_id_map=(flags&2)!=0;
        if(result.has_plan)result.plan=p.fingerprint();
        if(result.has_id_map)result.id_map=p.fingerprint();
        const auto group_count=p.le(4);require(group_count>=1&&group_count<=4096,"too many groups");
        std::set<std::string> group_ids;std::size_t total=0;
        for(std::size_t i=0;i<group_count;++i){
            Group g;g.id=p.str();g.name=p.str();g.metadata_json=p.str();
            Json json{g.metadata_json,0};json.check();
            require(group_ids.insert(g.id).second,"duplicate group ID");
            const auto entries=p.le(4);require(entries>=1&&entries<=kMaxEntries-total,"too many entries");total+=static_cast<std::size_t>(entries);
            std::set<Target> targets;
            for(std::size_t j=0;j<entries;++j){
                Entry e;const auto path_count=p.le(4);require(path_count>=1&&path_count<=64,"invalid path count");
                for(std::size_t k=0;k<path_count;++k)e.path.push_back(p.str());
                e.slot=p.str();e.dtype=static_cast<DType>(p.le(1));const auto bytes=width(e.dtype);
                const auto rank=p.le(1);require(rank<=1,"invalid rank");e.vector=rank==1;
                const auto n=e.vector?p.le(4):1;require(n>=1&&n<=1048576&&n<=(p.size-p.pos)/bytes,"invalid element count");
                require(targets.insert(target(e)).second,"duplicate group target");
                e.count=static_cast<std::size_t>(n);
                const auto begin=p.pos;
                for(std::size_t k=0;k<n;++k){const auto x=p.le(bytes);validate_bits(e.dtype,x);}
                e.packed.assign(p.data+begin,p.data+p.pos);
                g.entries.push_back(std::move(e));
            }
            result.groups.push_back(std::move(g));
        }
        require(p.pos==p.size,"trailing payload bytes");
        output=std::move(result);error.clear();return true;
    }catch(const std::exception& e){error=e.what();return false;}
}
bool select(const Bundle& bundle,const std::vector<std::string>& ids,std::vector<const Entry*>& output,std::string& error){
    try{
        require(!ids.empty(),"empty selected group IDs");
        std::set<std::string> remaining(ids.begin(),ids.end());
        require(remaining.size()==ids.size(),"duplicate selected group ID");
        std::vector<const Entry*> result;std::set<Target> targets;
        for(const Group& g:bundle.groups){
            if(!remaining.erase(g.id))continue;
            for(const Entry& e:g.entries){require(targets.insert(target(e)).second,"overlapping active group targets");result.push_back(&e);}
        }
        require(remaining.empty(),"unknown selected group ID");
        output=std::move(result);error.clear();return true;
    }catch(const std::exception& e){error=e.what();return false;}
}
bool prepare(const Bundle& bundle,const Bundle& expected_identity,const std::vector<std::string>& ids,
             const std::vector<TargetSpec>& allowlist,std::vector<Binding>& output,std::string& error){
    try{
        require(bundle.graph==expected_identity.graph,"graph fingerprint mismatch");
        require(!bundle.has_plan||(expected_identity.has_plan&&bundle.plan==expected_identity.plan),"plan fingerprint mismatch");
        require(!bundle.has_id_map||(expected_identity.has_id_map&&bundle.id_map==expected_identity.id_map),"id map fingerprint mismatch");
        std::vector<const Entry*> entries;
        if(!select(bundle,ids,entries,error))return false;
        std::map<Target,std::size_t> targets;
        for(std::size_t i=0;i<allowlist.size();++i){
            const auto& spec=allowlist[i];
            require(targets.insert(std::make_pair(Target(spec.path,spec.slot),i)).second,"ambiguous trusted target");
        }
        std::vector<Binding> result;
        for(const auto* e:entries){
            auto it=targets.find(target(*e));require(it!=targets.end(),"target not allowed");
            const auto& spec=allowlist[it->second];
            require(e->dtype==spec.dtype&&e->vector==spec.vector&&e->count==spec.count,"target type or shape mismatch");
            result.push_back(Binding{e,it->second});
        }
        output=std::move(result);error.clear();return true;
    }catch(const std::exception& e){error=e.what();return false;}
}
bool pack_prepared(const std::vector<Binding>& bindings,std::size_t max_bytes,
                   PreparedPack& output,std::string& error){
    try{
        require(max_bytes<=kMaxPayload,"arena exceeds format safety cap");
        require(!bindings.empty()&&bindings.size()<=kMaxEntries,"invalid binding count");
        PreparedPack result;
        std::set<std::size_t> seen;
        std::size_t total=0;
        // Pass 1 computes the entire layout before allocating or copying data.
        for(const auto& b:bindings){
            require(b.entry!=nullptr,"null prepared binding");
            require(seen.insert(b.target_index).second,"duplicate prepared target");
            const auto& e=*b.entry;const auto bytes=width(e.dtype);
            require(e.count>=1&&e.count<=1048576&&(e.vector||e.count==1),"invalid prepared shape");
            require(e.count<=max_bytes/bytes&&e.packed.size()==e.count*bytes,"invalid prepared byte count");
            const auto padding=(bytes-total%bytes)%bytes;
            require(padding<=max_bytes-total,"arena padding exceeds budget");
            total+=padding;
            require(e.packed.size()<=max_bytes-total,"arena payload exceeds budget");
            for(std::size_t i=0;i<e.count;++i)validate_bits(e.dtype,e.element_bits(i));
            result.entries.push_back(PackedEntry{b.target_index,e.dtype,e.vector,e.count,total,e.packed.size()});
            total+=e.packed.size();
        }
        // Pass 2 copies into one zero-initialized arena. No package/entry pointers escape.
        result.arena.resize(total,0);
        for(std::size_t i=0;i<bindings.size();++i){
            const auto& src=bindings[i].entry->packed;
            std::copy(src.begin(),src.end(),result.arena.begin()+result.entries[i].offset);
        }
        output=std::move(result);error.clear();return true;
    }catch(const std::exception& e){error=e.what();return false;}
}
bool prepare_pack(const Bundle& bundle,const Bundle& trusted_identity,
                  const std::vector<std::string>& ids,const std::vector<TargetSpec>& allowlist,
                  std::size_t max_bytes,PreparedPack& output,std::string& error){
    try{
        std::vector<Binding> bindings;
        if(!prepare(bundle,trusted_identity,ids,allowlist,bindings,error))return false;
        PreparedPack result;
        if(!pack_prepared(bindings,max_bytes,result,error))return false;
        const std::set<std::string> selected(ids.begin(),ids.end());
        for(const auto& g:bundle.groups)if(selected.count(g.id))result.selected_group_ids.push_back(g.id);
        output=std::move(result);error.clear();return true;
    }catch(const std::exception& e){error=e.what();return false;}
}
static long double numeric_value(const Entry& e,std::size_t i){
    const std::uint64_t bits=e.element_bits(i);
    switch(e.dtype){
        case DType::F32:{const std::uint32_t b=static_cast<std::uint32_t>(bits);float v;std::memcpy(&v,&b,4);return v;}
        case DType::F64:{double v;std::memcpy(&v,&bits,8);return v;}
        case DType::I32:{const std::uint32_t b=static_cast<std::uint32_t>(bits);std::int32_t v;std::memcpy(&v,&b,4);return v;}
        case DType::I64:{std::int64_t v;std::memcpy(&v,&bits,8);return static_cast<long double>(v);}
        default:return static_cast<long double>(bits);
    }
}
bool match_portable(const Bundle& bundle,const Bundle& trusted_identity,
                    const std::vector<std::string>& ids,const std::vector<TargetSpec>& allowlist,
                    std::vector<Binding>& bindings,CompatibilityMatch& match,std::string& error){
    try{
        std::vector<const Entry*> entries;
        if(!select(bundle,ids,entries,error))return false;
        std::map<Target,std::size_t> targets;
        for(std::size_t i=0;i<allowlist.size();++i){
            const auto& spec=allowlist[i];
            require(targets.emplace(Target(spec.path,spec.slot),i).second,"ambiguous trusted target");
        }
        CompatibilityMatch result;
        result.fingerprint_matches=bundle.graph==trusted_identity.graph&&
            (!bundle.has_plan||(trusted_identity.has_plan&&bundle.plan==trusted_identity.plan))&&
            (!bundle.has_id_map||(trusted_identity.has_id_map&&bundle.id_map==trusted_identity.id_map));
        std::vector<Binding> matched;
        std::set<const Entry*> accepted;
        std::set<std::size_t> present;
        for(const auto* e:entries){
            const auto it=targets.find(target(*e));
            std::string reason;
            if(it==targets.end()){++result.file_only;reason="unknown or unavailable slot";}
            else{
                present.insert(it->second);
                const auto& spec=allowlist[it->second];
                if(e->dtype!=spec.dtype||e->vector!=spec.vector||e->count!=spec.count)reason="type or shape mismatch";
                else if(spec.limited){
                    for(std::size_t i=0;i<e->count;++i){
                        const auto v=numeric_value(*e,i);
                        if(!(v>=spec.lo&&v<=spec.hi)){reason="value outside declared range";break;}
                    }
                }
                if(!reason.empty())++result.incompatible;
                else{matched.push_back({e,it->second});accepted.insert(e);}
            }
            if(!reason.empty()&&result.skipped.size()<100){
                std::string key;
                for(const auto& part:e->path){if(!key.empty())key+="/";key+=part;}
                result.skipped.push_back(key+"."+e->slot+": "+reason);
            }
        }
        result.matched=matched.size();result.model_only=allowlist.size()-present.size();
        const std::set<std::string> selected(ids.begin(),ids.end());
        for(const auto& group:bundle.groups)if(selected.count(group.id)&&
            std::none_of(group.entries.begin(),group.entries.end(),[&](const Entry& e){return accepted.count(&e)!=0;}))
            result.empty_groups.push_back(group.id);
        match=std::move(result);bindings=std::move(matched);error.clear();return true;
    }catch(const std::exception& e){error=e.what();return false;}
}
bool prepare_portable_pack(const Bundle& bundle,const Bundle& trusted_identity,
                           const std::vector<std::string>& ids,const std::vector<TargetSpec>& allowlist,
                           std::size_t max_bytes,PreparedPack& output,CompatibilityMatch& match,std::string& error){
    std::vector<Binding> bindings;
    if(!match_portable(bundle,trusted_identity,ids,allowlist,bindings,match,error))return false;
    if(!match.empty_groups.empty()){
        error="no compatible entries in selected group: "+match.empty_groups.front();
        if(!match.skipped.empty())error+=" ("+match.skipped.front()+")";
        return false;
    }
    PreparedPack result;
    if(!pack_prepared(bindings,max_bytes,result,error))return false;
    const std::set<std::string> selected(ids.begin(),ids.end());
    for(const auto& g:bundle.groups)if(selected.count(g.id))result.selected_group_ids.push_back(g.id);
    output=std::move(result);error.clear();return true;
}
bool dispatch_prepared(const PreparedPack& pack,const std::vector<TargetSpec>& allowlist,
                       DispatchSink& sink,std::string& error){
    bool started=false;
    try{
        require(!pack.entries.empty()&&pack.entries.size()<=kMaxEntries&&pack.arena.size()<=kMaxPayload,"invalid pack size");
        require(!pack.selected_group_ids.empty()&&pack.selected_group_ids.size()<=4096,"invalid selected group metadata");
        std::set<std::string> group_ids;
        for(const auto& id:pack.selected_group_ids)require(!id.empty()&&id.size()<=kMaxString&&valid_utf8(id)&&id.find(char(0))==std::string::npos&&group_ids.insert(id).second,"invalid selected group ID");
        std::size_t total=0;std::set<std::size_t> seen;
        std::set<Target> targets;
        for(const auto& e:pack.entries){
            require(e.target_index<allowlist.size()&&seen.insert(e.target_index).second,"invalid or duplicate dispatch target");
            const auto& spec=allowlist[e.target_index];
            require(targets.insert(Target(spec.path,spec.slot)).second,"ambiguous dispatch target");
            require(e.dtype==spec.dtype&&e.vector==spec.vector&&e.count==spec.count,"dispatch target type or shape mismatch");
            const auto bytes=width(e.dtype);
            require(e.count>=1&&e.count<=1048576&&(e.vector||e.count==1)&&e.count<=kMaxPayload/bytes&&e.byte_size==e.count*bytes,"invalid dispatch byte count");
            const auto padding=(bytes-total%bytes)%bytes;
            require(padding<=pack.arena.size()-total,"invalid dispatch padding");
            for(std::size_t p=total;p<total+padding;++p)require(pack.arena[p]==0,"nonzero dispatch padding");
            total+=padding;
            require(e.offset==total&&e.byte_size<=pack.arena.size()-total,"invalid dispatch range");
            Reader data{pack.arena.data()+e.offset,e.byte_size,0};
            for(std::size_t j=0;j<e.count;++j)validate_bits(e.dtype,data.le(bytes));
            total+=e.byte_size;
        }
        require(total==pack.arena.size(),"trailing dispatch arena bytes");
        started=true;
        require(sink.begin(pack.entries.size(),pack.arena.size()),"dispatch begin failed");
        for(const auto& e:pack.entries)require(sink.stage(e,pack.arena.data()+e.offset),"dispatch stage failed");
        require(sink.commit(),"dispatch commit failed");
        started=false;error.clear();return true;
    }catch(const std::exception& e){if(started)sink.abort();error=e.what();return false;}
     catch(...){if(started)sink.abort();error="dispatch sink raised an unknown exception";return false;}
}
} // namespace tuning
} // namespace orpheus_runtime

#include "orpheus_bridge_endpoint.h"

#include <string.h>

static int bridge_response(
    const OrpheusMessageHeader* request,
    uint32_t flags,
    const void* payload,
    size_t payload_len,
    uint8_t* response,
    size_t response_cap,
    size_t* response_len) {
    const size_t words = (payload_len + 3u) / 4u;
    const size_t padded_len = words * 4u;
    const size_t total = sizeof(OrpheusMessageHeader) + padded_len;
    if (words > 1023u || total > response_cap) return ORPHEUS_ERR_OUT_OF_MEMORY;

    OrpheusMessageHeader header;
    header.route_id = request->route_id;
    header.bits = ORPHEUS_MSG_MAKE(
        ORPHEUS_MSG_RESPONSE, flags, ORPHEUS_MSG_CALL_ID(request), (uint32_t)words);
    memcpy(response, &header, sizeof(header));
    if (payload_len > 0u && payload != NULL) {
        memcpy(response + sizeof(header), payload, payload_len);
    }
    if (padded_len > payload_len) {
        memset(response + sizeof(header) + payload_len, 0, padded_len - payload_len);
    }
    *response_len = total;
    return ORPHEUS_OK;
}

static int bridge_map_response(
    OrpheusBridgeEndpoint* endpoint,
    const OrpheusMessageHeader* request,
    const uint8_t* payload,
    size_t payload_len,
    uint8_t* response,
    size_t response_cap,
    size_t* response_len) {
    OrpheusBridgeMapRequest map_request = {0u, 0u};
    if (payload_len >= sizeof(map_request)) {
        memcpy(&map_request, payload, sizeof(map_request));
    }
    const size_t total_entries = endpoint->backend.map_count != NULL
        ? endpoint->backend.map_count(endpoint->backend.context) : 0u;
    if (map_request.start > total_entries) map_request.start = (uint32_t)total_entries;

    const size_t header_size = sizeof(OrpheusBridgeMapPage);
    const size_t max_entries = response_cap > sizeof(OrpheusMessageHeader) + header_size
        ? (response_cap - sizeof(OrpheusMessageHeader) - header_size)
            / sizeof(OrpheusBridgeMapEntry)
        : 0u;
    size_t limit = map_request.limit > 0u ? map_request.limit : max_entries;
    if (limit > max_entries) limit = max_entries;
    if (limit > total_entries - map_request.start) {
        limit = total_entries - map_request.start;
    }

    uint8_t payload_out[ORPHEUS_BRIDGE_MAX_MESSAGE - sizeof(OrpheusMessageHeader)];
    OrpheusBridgeMapPage page = {
        map_request.start,
        (uint32_t)total_entries,
        (uint32_t)limit,
        0u,
    };
    memcpy(payload_out, &page, sizeof(page));
    size_t count = 0u;
    for (; count < limit; ++count) {
        OrpheusBridgeMapEntry entry;
        if (endpoint->backend.map_get == NULL ||
            endpoint->backend.map_get(
                endpoint->backend.context, map_request.start + count, &entry) != ORPHEUS_OK) {
            break;
        }
        memcpy(payload_out + header_size + count * sizeof(entry), &entry, sizeof(entry));
    }
    page.count = (uint32_t)count;
    memcpy(payload_out, &page, sizeof(page));
    return bridge_response(
        request, ORPHEUS_MSG_FLAG_ERROR & 0u, payload_out,
        header_size + count * sizeof(OrpheusBridgeMapEntry),
        response, response_cap, response_len);
}

/* 固定记录分页；繁忙快照明确返回错误，下次轮询重试。 */
static int bridge_fault_response(OrpheusBridgeEndpoint* e,const OrpheusMessageHeader* request,
 const uint8_t* payload,size_t size,uint8_t* response,size_t cap,size_t* length) {
    uint32_t args[4]={0,0,0,0},page[4],count=0,total,start,limit;
    uint8_t out[ORPHEUS_BRIDGE_MAX_MESSAGE-sizeof(OrpheusMessageHeader)];
    int rc=ORPHEUS_OK;
    if(!e->backend.fault_count || !e->backend.fault_get || (size!=8 && size!=16))
        return bridge_response(request,ORPHEUS_MSG_FLAG_ERROR,NULL,0,response,cap,length);
    memcpy(args,payload,size);
    if(size==16) {
        rc=e->backend.fault_clear ? e->backend.fault_clear(e->backend.context,args[0],args[1],args[2]) : ORPHEUS_ERR_INVALID_ARG;
        return bridge_response(request,rc?ORPHEUS_MSG_FLAG_ERROR:0,NULL,0,response,cap,length);
    }
    total=(uint32_t)e->backend.fault_count(e->backend.context);
    start=args[0]>total?total:args[0];
    limit=cap>24?(uint32_t)((cap-24)/sizeof(OrpheusFaultRecord)):0;
    {
        uint32_t requested=args[1]&~ORPHEUS_BRIDGE_FAULT_SPARSE;
        uint32_t next=start;
        if(requested && requested<limit) limit=requested;
        while(next<total && count<limit) {
            OrpheusFaultRecord record;
            rc=e->backend.fault_get(e->backend.context,next,&record);
            if(rc) break;
            next++;
            if((args[1]&ORPHEUS_BRIDGE_FAULT_SPARSE) && !record.count && !record.flags) continue;
            memcpy(out+16+count*sizeof(record),&record,sizeof(record));
            count++;
        }
        if(rc || (next<total && !limit))
            return bridge_response(request,ORPHEUS_MSG_FLAG_ERROR,NULL,0,response,cap,length);
        page[0]=start;page[1]=total;page[2]=count;page[3]=next;memcpy(out,page,16);
    }
    return bridge_response(request,0,out,16+count*sizeof(OrpheusFaultRecord),response,cap,length);
}

static int bridge_fault_names(OrpheusBridgeEndpoint* e,const OrpheusMessageHeader* request,
 const uint8_t* payload,size_t size,uint8_t* response,size_t cap,size_t* length) {
    uint32_t args[2], page[4],start,total,count=0;
    size_t used=16;
    uint8_t out[ORPHEUS_BRIDGE_MAX_MESSAGE-8];
    if(size!=8 || !e->backend.fault_name || !e->backend.fault_count)
        return bridge_response(request,ORPHEUS_MSG_FLAG_ERROR,NULL,0,response,cap,length);
    memcpy(args,payload,8);total=(uint32_t)e->backend.fault_count(e->backend.context);
    start=args[0]>total?total:args[0];
    while(start+count<total && (!args[1] || count<args[1])) {
        const char* name=e->backend.fault_name(e->backend.context,start+count);
        uint32_t item[2];size_t n,padded;
        if(!name) return bridge_response(request,ORPHEUS_MSG_FLAG_ERROR,NULL,0,response,cap,length);
        n=strlen(name);padded=(n+3)&~(size_t)3;
        if(used+8+padded+8>cap) break;
        item[0]=start+count;item[1]=(uint32_t)n;
        memcpy(out+used,item,8);memset(out+used+8,0,padded);memcpy(out+used+8,name,n);
        used+=8+padded;count++;
    }
    if(start<total && !count) return bridge_response(request,ORPHEUS_MSG_FLAG_ERROR,NULL,0,response,cap,length);
    page[0]=start;page[1]=total;page[2]=count;page[3]=0;memcpy(out,page,16);
    return bridge_response(request,0,out,used,response,cap,length);
}

void orpheus_bridge_endpoint_init(
    OrpheusBridgeEndpoint* endpoint,
    const OrpheusBridgeBackend* backend,
    const OrpheusBridgeHello* hello,
    const OrpheusBridgeIdentity* identity) {
    if (endpoint == NULL) return;
    memset(endpoint, 0, sizeof(*endpoint));
    if (backend != NULL) endpoint->backend = *backend;
    if (hello != NULL) endpoint->hello = *hello;
    if (identity != NULL) endpoint->identity = *identity;
    endpoint->hello.protocol_version = ORPHEUS_BRIDGE_PROTOCOL_VERSION;
    endpoint->hello.abi_version = ORPHEUS_ABI_VERSION;
    if (endpoint->hello.max_message == 0u ||
        endpoint->hello.max_message > ORPHEUS_BRIDGE_MAX_MESSAGE) {
        endpoint->hello.max_message = ORPHEUS_BRIDGE_MAX_MESSAGE;
    }
    endpoint->hello.capabilities |= ORPHEUS_BRIDGE_CAP_HALF_DUPLEX;
    if(endpoint->backend.request_quiesce && endpoint->backend.execution_state)
        endpoint->hello.capabilities |= ORPHEUS_BRIDGE_CAP_QUIESCE;
    if(endpoint->backend.fault_count && endpoint->backend.fault_get && endpoint->backend.fault_name) endpoint->hello.capabilities |= ORPHEUS_BRIDGE_CAP_FAULTS;
    if (endpoint->backend.map_count != NULL && endpoint->backend.map_get != NULL) {
        endpoint->hello.capabilities |= ORPHEUS_BRIDGE_CAP_MAP;
        endpoint->identity.id_count = (uint32_t)endpoint->backend.map_count(
            endpoint->backend.context);
    }
    if (endpoint->backend.request_stop != NULL) {
        endpoint->hello.capabilities |= ORPHEUS_BRIDGE_CAP_STOP;
    }
    endpoint->hello.capabilities &= ~ORPHEUS_BRIDGE_CAP_HOST_AUDIO;
    if (endpoint->backend.host_audio_status != NULL &&
        endpoint->hello.max_message >= sizeof(OrpheusMessageHeader) + sizeof(OrpheusBridgeHostAudioStatus))
        endpoint->hello.capabilities |= ORPHEUS_BRIDGE_CAP_HOST_AUDIO;
    endpoint->hello.capabilities &= ~ORPHEUS_BRIDGE_CAP_TUNING_HOT_APPLY;
    if (endpoint->backend.tuning_hot_apply != NULL &&
        endpoint->hello.max_message >= sizeof(OrpheusMessageHeader)+sizeof(OrpheusBridgeHotTuningResult))
        endpoint->hello.capabilities |= ORPHEUS_BRIDGE_CAP_TUNING_HOT_APPLY;
    if(!(endpoint->hello.capabilities&ORPHEUS_BRIDGE_CAP_TUNING_HOT_APPLY))
        endpoint->hello.capabilities &= ~ORPHEUS_BRIDGE_CAP_TUNING_HOT_BULK;

    endpoint->hello.capabilities &= ~ORPHEUS_BRIDGE_CAP_RESOURCES;
    if (endpoint->backend.resource && endpoint->backend.execution_state &&
        endpoint->backend.resource_fingerprint && strlen(endpoint->backend.resource_fingerprint) == 64u &&
        endpoint->hello.max_message >= 92u)
        endpoint->hello.capabilities |= ORPHEUS_BRIDGE_CAP_RESOURCES;
    endpoint->hello.capabilities &= ~ORPHEUS_BRIDGE_CAP_BULK_FRAGMENT;
    if (endpoint->hello.max_message >= 32u) {
        endpoint->bulk = orpheus_bridge_bulk_create(
            endpoint->backend.context, endpoint->backend.bulk_target, endpoint->backend.now_ms);
        if (endpoint->bulk != NULL)
            endpoint->hello.capabilities |= ORPHEUS_BRIDGE_CAP_BULK_FRAGMENT;
    }
}

void orpheus_bridge_endpoint_destroy(OrpheusBridgeEndpoint* endpoint) {
    if (endpoint == NULL) return;
    orpheus_bridge_bulk_destroy(endpoint->bulk);
    endpoint->bulk = NULL;
}

int orpheus_bridge_endpoint_process(
    OrpheusBridgeEndpoint* endpoint,
    const uint8_t* request_bytes,
    size_t request_len,
    uint8_t* response,
    size_t response_cap,
    size_t* response_len) {
    if (endpoint == NULL || request_bytes == NULL || response == NULL ||
        response_len == NULL || request_len < sizeof(OrpheusMessageHeader)) {
        return ORPHEUS_ERR_INVALID_ARG;
    }
    *response_len = 0u;
    OrpheusMessageHeader request;
    memcpy(&request, request_bytes, sizeof(request));
    const size_t payload_len = (size_t)ORPHEUS_MSG_PAYLOAD_WORDS(&request) * 4u;
    if (ORPHEUS_MSG_TYPE(&request) != ORPHEUS_MSG_CALL ||
        request_len != sizeof(request) + payload_len) {
        endpoint->stats.errors++;
        return ORPHEUS_ERR_INVALID_ARG;
    }

    endpoint->stats.calls++;
    if (response_cap > ORPHEUS_BRIDGE_MAX_MESSAGE) response_cap = ORPHEUS_BRIDGE_MAX_MESSAGE;
    if (response_cap > endpoint->hello.max_message) response_cap = endpoint->hello.max_message;
    const uint8_t* payload = request_bytes + sizeof(request);
    int result = ORPHEUS_OK;
    const uint32_t flags = ORPHEUS_MSG_FLAGS(&request);
    if (request_len > endpoint->hello.max_message ||
        (flags != 0u && flags != ORPHEUS_MSG_FLAG_FRAGMENT)) {
        endpoint->stats.errors++;
        return bridge_response(&request, ORPHEUS_MSG_FLAG_ERROR, NULL, 0u,
            response, response_cap, response_len);
    }
    if (flags == ORPHEUS_MSG_FLAG_FRAGMENT) {
        result = orpheus_bridge_bulk_message(
            endpoint->bulk, &request, payload, payload_len,
            response, response_cap, response_len);
        OrpheusMessageHeader reply;
        if (result != ORPHEUS_OK) endpoint->stats.errors++;
        else if (*response_len >= sizeof(reply)) {
            memcpy(&reply, response, sizeof(reply));
            if (ORPHEUS_MSG_FLAGS(&reply) & ORPHEUS_MSG_FLAG_ERROR) endpoint->stats.errors++;
        }
        return result;
    }
    switch (request.route_id) {
        case ORPHEUS_BRIDGE_ROUTE_HELLO:
            orpheus_bridge_bulk_reset_session(endpoint->bulk);
            result = bridge_response(&request, 0u, &endpoint->hello,
                sizeof(endpoint->hello), response, response_cap, response_len);
            break;
        case ORPHEUS_BRIDGE_ROUTE_IDENTITY:
            result = bridge_response(&request, 0u, &endpoint->identity,
                sizeof(endpoint->identity), response, response_cap, response_len);
            break;
        case ORPHEUS_BRIDGE_ROUTE_STOP:
            endpoint->stop_requested = true;
            if (endpoint->backend.request_stop != NULL) {
                endpoint->backend.request_stop(endpoint->backend.context);
            }
            result = bridge_response(&request, 0u, NULL, 0u,
                response, response_cap, response_len);
            break;
        case ORPHEUS_BRIDGE_ROUTE_STATS:
            result = bridge_response(&request, 0u, &endpoint->stats,
                sizeof(endpoint->stats), response, response_cap, response_len);
            break;
        case ORPHEUS_BRIDGE_ROUTE_RESOURCES: {
            /* 64 字符布局指纹 + 小端 id/offset/size/write。与旧槽路由完全隔离。 */
            uint32_t args[4] = {0};
            if (payload_len >= 80u) memcpy(args, payload + 64u, sizeof(args));
            const uint32_t id = args[0], offset = args[1], size = args[2], write = args[3];
            const uint32_t state = endpoint->backend.execution_state
                ? endpoint->backend.execution_state(endpoint->backend.context) : 0u;
            if (!(endpoint->hello.capabilities & ORPHEUS_BRIDGE_CAP_RESOURCES) ||
                (state != 1 && state != 3) || (id >> 28) >= 3 || write > 1 ||
                (write && !(endpoint->identity.flags & ORPHEUS_BRIDGE_IDENTITY_FLAG_WRITABLE)) ||
                !size || size > ORPHEUS_BRIDGE_MAX_MESSAGE - 8u ||
                payload_len != 80u + (write ? ((size + 3u) & ~3u) : 0u) ||
                memcmp(payload, endpoint->backend.resource_fingerprint, 64u) ||
                (!write && 8u + ((size + 3u) & ~3u) > response_cap)) {
                result = bridge_response(&request, ORPHEUS_MSG_FLAG_ERROR, NULL, 0,
                                         response, response_cap, response_len);
                break;
            }
            int rc = endpoint->backend.resource(endpoint->backend.context, id, offset, size, (int)write,
                write ? (void*)(payload + 80u) : (void*)(response + sizeof(request)));
            result = bridge_response(&request, rc ? ORPHEUS_MSG_FLAG_ERROR : 0u, NULL,
                                     (rc || write) ? 0u : size, response, response_cap, response_len);
            break;
        }
        case ORPHEUS_BRIDGE_ROUTE_HOST_AUDIO: {
            OrpheusBridgeHostAudioStatus status;
            memset(&status, 0, sizeof(status));
            if (payload_len || !(endpoint->hello.capabilities & ORPHEUS_BRIDGE_CAP_HOST_AUDIO) ||
                endpoint->backend.host_audio_status(endpoint->backend.context, &status) != ORPHEUS_OK) {
                result = bridge_response(&request, ORPHEUS_MSG_FLAG_ERROR, NULL, 0u,
                    response, response_cap, response_len);
            } else {
                result = bridge_response(&request, 0u, &status, sizeof(status),
                    response, response_cap, response_len);
            }
            break;
        }
        case ORPHEUS_BRIDGE_ROUTE_TUNING_HOT_APPLY: {
            uint32_t path_len=0;
            bool valid=payload_len>=4u;
            if(valid){
                /* Native local endpoint runs little-endian; explicit wire read. */
                path_len=(uint32_t)payload[0]|((uint32_t)payload[1]<<8)|((uint32_t)payload[2]<<16)|((uint32_t)payload[3]<<24);
                valid=path_len>0&&path_len<=payload_len-4u&&payload_len==4u+((path_len+3u)&~3u);
                if(valid)for(size_t i=0;i<payload_len-4u;++i)
                    if((i<path_len&&payload[4u+i]==0)||(i>=path_len&&payload[4u+i]!=0)){valid=false;break;}
            }
            if(!valid||!(endpoint->hello.capabilities&ORPHEUS_BRIDGE_CAP_TUNING_HOT_APPLY)){
                result=bridge_response(&request,ORPHEUS_MSG_FLAG_ERROR,NULL,0,response,response_cap,response_len);break;
            }
            OrpheusBridgeHotTuningResult reply={1u,0u,0u};
            if(!orpheus_bridge_bulk_has_pending_transfer(endpoint->bulk)&&
               endpoint->backend.tuning_hot_apply(endpoint->backend.context,payload+4u,path_len,&reply)!=ORPHEUS_OK){
                result=bridge_response(&request,ORPHEUS_MSG_FLAG_ERROR,NULL,0,response,response_cap,response_len);break;
            }
            result=bridge_response(&request,0,&reply,sizeof(reply),response,response_cap,response_len);break;
        }
        case ORPHEUS_BRIDGE_ROUTE_EXECUTION: {
            if(payload_len) {
                uint32_t command=0;
                if(payload_len!=4 || !endpoint->backend.request_quiesce) {
                    result=bridge_response(&request,ORPHEUS_MSG_FLAG_ERROR,NULL,0,response,response_cap,response_len);break;
                }
                memcpy(&command,payload,4);
                if(command!=1) { result=bridge_response(&request,ORPHEUS_MSG_FLAG_ERROR,NULL,0,response,response_cap,response_len);break; }
                endpoint->backend.request_quiesce(endpoint->backend.context);
            }
            uint32_t state=endpoint->backend.execution_state ? endpoint->backend.execution_state(endpoint->backend.context) : 0;
            result=bridge_response(&request,0,&state,sizeof(state),response,response_cap,response_len);
            break;
        }
        case ORPHEUS_BRIDGE_ROUTE_FAULT_NAMES:
            result=bridge_fault_names(endpoint,&request,payload,payload_len,response,response_cap,response_len);
            break;
        case ORPHEUS_BRIDGE_ROUTE_FAULTS:
            result=bridge_fault_response(endpoint,&request,payload,payload_len,response,response_cap,response_len);
            break;
        case ORPHEUS_BRIDGE_ROUTE_MAP:
            result = bridge_map_response(endpoint, &request, payload, payload_len,
                response, response_cap, response_len);
            break;
        default:
            if ((request.route_id & 0xFFFF0000u) == ORPHEUS_BRIDGE_SYSTEM_PREFIX ||
                endpoint->backend.dispatch == NULL) {
                result = bridge_response(&request, ORPHEUS_MSG_FLAG_ERROR, NULL, 0u,
                    response, response_cap, response_len);
            } else {
                if (payload_len != 0u &&
                    orpheus_bridge_bulk_write_locked(endpoint->bulk, request.route_id)) {
                    result = bridge_response(&request, ORPHEUS_MSG_FLAG_ERROR, NULL, 0u,
                        response, response_cap, response_len);
                } else {
                    result = endpoint->backend.dispatch(
                        endpoint->backend.context, request_bytes, request_len,
                        response, response_cap, response_len);
                }
            }
            break;
    }
    if (result != ORPHEUS_OK || *response_len == 0u) endpoint->stats.errors++;
    return result;
}

bool orpheus_bridge_endpoint_should_stop(const OrpheusBridgeEndpoint* endpoint) {
    return endpoint != NULL && endpoint->stop_requested;
}

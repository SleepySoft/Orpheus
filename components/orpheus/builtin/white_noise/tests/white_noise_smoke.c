#include "orpheus_abi.h"
#include <stdlib.h>
#include <stdio.h>
#include <math.h>
#include <string.h>
#define REQUIRE(x) do {if(!(x)){fprintf(stderr,"line %d: %s\n",__LINE__,#x);return 1;}}while(0)
extern const OrpheusComponentInterface* orpheus_get_interface(void);
enum {N=16384};
static float whole[2*N], pieces[2*N], other[2*N];
int main(void) {
  const OrpheusComponentInterface* api=orpheus_get_interface();
  const OrpheusComponentDescriptor* desc=api->get_descriptor();
  void* storage=calloc(1,desc->state_size),*state=NULL;
  const char* ids[]={"channels","seed","amplitude"};
  OrpheusValue values[]={{.type=ORPHEUS_VALUE_INT,.value.i32=2},{.type=ORPHEUS_VALUE_INT,.value.i32=17},{.type=ORPHEUS_VALUE_FLOAT,.value.f32=0.5f}};
  OrpheusConfig cfg={.sample_rate=2000,.block_size=N,.channels=2,.param_ids=ids,.param_values=values,.param_count=3,.state_block=storage};
  REQUIRE(api->create(&state,&cfg)==ORPHEUS_OK && api->prepare(state,&cfg)==ORPHEUS_OK);
  OrpheusBuffer b={.data=whole,.format=ORPHEUS_FORMAT_F32,.channels=2,.frame_capacity=N,.interleaved=true};
  OrpheusBuffer* outputs[]={&b};
  OrpheusProcessContext ctx={.outputs=outputs,.output_count=1,.frame_count=N,.sample_rate=2000,.trigger_input=0};
  REQUIRE(api->process(state,&ctx)==ORPHEUS_OK && b.frame_count==N);
  REQUIRE(api->reset(state)==ORPHEUS_OK);
  ctx.frame_count=1;
  for(int i=0;i<N;i++){b.data=pieces+2*i;b.frame_capacity=1;b.frame_count=0;REQUIRE(api->process(state,&ctx)==ORPHEUS_OK);}
  REQUIRE(!memcmp(whole,pieces,sizeof(whole)));
  double a=0,bavg=0,aa=0,bb=0,ab=0;
  for(int i=0;i<N;i++){double x=whole[2*i],y=whole[2*i+1];REQUIRE(fabs(x)<.5&&fabs(y)<.5);a+=x;bavg+=y;aa+=x*x;bb+=y*y;ab+=x*y;}
  double corr=(ab-a*bavg/N)/sqrt((aa-a*a/N)*(bb-bavg*bavg/N));
  printf("mean=%f,%f RMS=%f,%f corr=%f\n",a/N,bavg/N,sqrt(aa/N),sqrt(bb/N),corr);
  REQUIRE(fabs(a/N)<.01&&fabs(bavg/N)<.01); REQUIRE(fabs(sqrt(aa/N)-.5/sqrt(3))<.01); REQUIRE(fabs(sqrt(bb/N)-.5/sqrt(3))<.01); REQUIRE(fabs(corr)<.03);
  REQUIRE(api->reset(state)==ORPHEUS_OK);
  OrpheusValue amp={.type=ORPHEUS_VALUE_FLOAT,.value.f32=0};
  REQUIRE(api->set_parameter(state,"amplitude",&amp)==ORPHEUS_OK);
  b.data=other;b.frame_capacity=N;ctx.frame_count=N/2;
  REQUIRE(api->process(state,&ctx)==ORPHEUS_OK);
  for(int i=0;i<N;i++) REQUIRE(other[i]==0);
  amp.value.f32=.5f;REQUIRE(api->set_parameter(state,"amplitude",&amp)==ORPHEUS_OK);
  REQUIRE(api->process(state,&ctx)==ORPHEUS_OK);
  REQUIRE(!memcmp(other,whole+N,N*sizeof(float)));
  REQUIRE(api->destroy(state)==ORPHEUS_OK);
  values[1].value.i32=19;state=NULL;
  REQUIRE(api->create(&state,&cfg)==ORPHEUS_OK&&api->prepare(state,&cfg)==ORPHEUS_OK);
  ctx.frame_count=N; REQUIRE(api->process(state,&ctx)==ORPHEUS_OK);
  double xsum=0,ysum=0,x2=0,y2=0,xy=0;
  for(int i=0;i<N;i++){double x=whole[2*i],y=other[2*i];xsum+=x;ysum+=y;x2+=x*x;y2+=y*y;xy+=x*y;}
  double cross=(xy-xsum*ysum/N)/sqrt((x2-xsum*xsum/N)*(y2-ysum*ysum/N));
  printf("seed17 vs seed19 corr=%f\n",cross); REQUIRE(fabs(cross)<.03);
  REQUIRE(api->destroy(state)==ORPHEUS_OK); free(storage); puts("PASS");return 0;
}
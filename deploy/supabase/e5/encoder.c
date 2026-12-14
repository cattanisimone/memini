// Fixed-shape forward pass for the pinned 12-layer E5-small BERT. No allocator.
// Decode the row-scaled int6 blocks once into float32. All math is float32.
#define D 384
#define MAX 64
#define ENTRY(name) __attribute__((export_name(#name)))
typedef float f4 __attribute__((vector_size(16)));
__attribute__((import_module("env"),import_name("exp"))) extern float exponential(float x);
static float parameters[22000000] __attribute__((aligned(16)));
static float x[MAX*D],q[MAX*D],k[MAX*D],v[MAX*D],context[MAX*D],wide[MAX*D*4],y[MAX*D];
static float *w;
static float block[150000];
ENTRY(staging) float *staging(void){return block;}
ENTRY(weights) float *weights(void){return parameters;}
ENTRY(inputs) float *inputs(void){return x;}
ENTRY(unpack) void unpack(int offset,int rows,int width){
    float *out=parameters+offset;
    unsigned char *bytes=(unsigned char *)(block+rows);
    if(offset<0 || rows<1 || rows>1536 || (width!=D && width!=4*D) || rows*(width+4)>sizeof(block) || offset>22000000-rows*width) return;
    // The packed scales precede the int6 matrix. Use separate staging space.
    for(int i=rows-1;i>=0;i--){
        float scale=block[i];
        for(int j=0;j<width;j+=4){
            int at=(i*width+j)/4*3;
            int bits=bytes[at]|(bytes[at+1]<<8)|(bytes[at+2]<<16);
            for(int z=0;z<4;z++){
                int a=(bits>>(z*6))&63;
                out[i*width+j+z]=scale*((a^32)-32);
            }
        }
    }
}
static void dense(float *a,float *b,int n,int in,int out){
    const float *matrix=w, *bias=w+in*out;
    w+=in*out+out;
    for(int row=0;row<out;row++){
        const f4 *m=(const f4 *)(matrix+row*in);
        for(int t=0;t<n;t++){
            const f4 *r=(const f4 *)(a+t*in);
            f4 c0={0},c1={0},c2={0},c3={0};
            for(int j=0;j<in/4;j+=4){
                c0+=r[j]*m[j]; c1+=r[j+1]*m[j+1];
                c2+=r[j+2]*m[j+2]; c3+=r[j+3]*m[j+3];
            }
            f4 c=(c0+c1)+(c2+c3);
            b[t*out+row]=bias[row]+(c[0]+c[1])+(c[2]+c[3]);
        }
    }
}
static void norm(float *a,int n){
    for(int t=0;t<n;t++,a+=D){
        float mu=0,ss=0;
        for(int j=0;j<D;j++) mu+=a[j];
        mu/=D;
        for(int j=0;j<D;j++){ float z=a[j]-mu;ss+=z*z; }
        float inv=1.0f/__builtin_sqrtf(ss/D+1e-12f);
        for(int j=0;j<D;j++) a[j]=(a[j]-mu)*inv*w[j]+w[D+j];
    }
    w+=2*D;
}
static void attention(int n){
    for(int t=0;t<n;t++) for(int h=0;h<D;h+=32){
        float scores[MAX],peak=-1e30f,sum=0;
        for(int i=0;i<n;i++){
            float dot=0;
            for(int j=0;j<32;j++) dot+=q[t*D+h+j]*k[i*D+h+j];
            scores[i]=dot*0.1767766953f;
            if(scores[i]>peak) peak=scores[i];
        }
        for(int i=0;i<n;i++){ scores[i]=exponential(scores[i]-peak);sum+=scores[i]; }
        for(int j=0;j<32;j++){
            float z=0;
            for(int i=0;i<n;i++) z+=scores[i]*v[i*D+h+j];
            context[t*D+h+j]=z/sum;
        }
    }
}
static float gelu(float z){
    float u=__builtin_fabsf(z)*0.7071067812f;
    float t=1.0f/(1.0f+0.3275911f*u);
    float tail=(((((1.061405429f*t-1.453152027f)*t+1.421413741f)*t-0.284496736f)*t+0.254829592f)*t)*exponential(-u*u);
    return 0.5f*z*(z<0?tail:2.0f-tail);
}
ENTRY(run) int run(int n){
    if(n<1||n>MAX) return 0;
    w=parameters;
    for(int j=0;j<n*D;j++) x[j]+=w[j];
    w+=MAX*D;
    norm(x,n);
    for(int l=0;l<12;l++){
        dense(x,q,n,D,D);dense(x,k,n,D,D);dense(x,v,n,D,D);
        attention(n);
        dense(context,y,n,D,D);
        for(int j=0;j<n*D;j++) x[j]+=y[j];
        norm(x,n);
        dense(x,wide,n,D,4*D);
        for(int j=0;j<n*D*4;j++) wide[j]=gelu(wide[j]);
        dense(wide,y,n,4*D,D);
        for(int j=0;j<n*D;j++) x[j]+=y[j];
        norm(x,n);
    }
    float ss=0;
    for(int j=0;j<D;j++){
        float sum=0;
        for(int t=0;t<n;t++) sum+=x[t*D+j];
        x[j]=sum;ss+=sum*sum;
    }
    float inv=1.0f/__builtin_sqrtf(ss);
    for(int j=0;j<D;j++) x[j]*=inv;
    return (int)(w-parameters);
}

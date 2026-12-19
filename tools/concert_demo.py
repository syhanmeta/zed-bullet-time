"""Package the synthetic concert as an offline single-viewer HTML preview."""
import base64
import json
from pathlib import Path
import sys

view = Path(__file__).resolve().parents[1]/"viewer"


def read(name):
    return (view/name).read_text(encoding="utf8")


def build():
    sys.path.insert(0,str(view.parent))
    from bt.concert_sound import theme
    html = read("concert.html").replace('<link rel="stylesheet" href="concert.css">',
                                        "<style>"+read("concert.css")+"</style>")
    math = read("btmath.js").replace("export ","")
    stage = read("stage.js").split("\n",1)[1].replace("export ","")
    viewer = read("concert.js").split("\n",1)[1]
    data = dict(audio=True,title="AFTERGLOW   /   Seoul",demo=True,count=0,radius=5,az=0,el=3,
                surround=True,tracks={},duration=24)
    viewer = viewer[:viewer.index("async function get")] + """
async function get(path){
 if(path==="music.wav")return fetch("data:audio/wav;base64,"+TRACK);
 return {json:async()=>path==="clock"?{elapsed:now()}:STAGE};
}
""" + viewer[viewer.index("async function main"):]
    viewer = viewer.replace("●  관람방 연결됨","오프라인 체험")
    script = "const TRACK="+json.dumps(base64.b64encode(theme()).decode())+";"+math+"\n"+stage+"\nconst STAGE="+json.dumps(data)+";\n"+viewer
    return html.replace('<script type="module" src="concert.js"></script>',
                        '<script type="module">'+script+'</script>')


if __name__=="__main__":
    Path(sys.argv[1]).write_text(build(),encoding="utf8")

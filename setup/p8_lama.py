"""Single synthetic local inpainting check for the P8 kit."""
import io
import uuid
from PIL import Image,ImageDraw
from bt.comfy_client import ComfyClient
from bt.comfy_workflows import lama_inpaint_workflow

client = ComfyClient("http://127.0.0.1:8188")
png = io.BytesIO()
image = Image.new("RGBA",(256,256),"#234865")
draw = ImageDraw.Draw(image)
draw.line((0,128,255,128),fill="white",width=8)
draw.rectangle((110,100,145,156),fill=(0,0,0,0))
image.save(png,"PNG")
name = client.upload_image(png.getvalue(),"p8_"+uuid.uuid4().hex+".png")
outputs = client.run(lama_inpaint_workflow(name),timeout_s=180)
result = Image.open(io.BytesIO(outputs[0]))
result.load()
if result.size!=image.size:
    raise ValueError("Unexpected output size")
print("PASS  Local LaMa",result.size)

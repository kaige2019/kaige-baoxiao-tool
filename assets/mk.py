from PIL import Image
src = Image.open("assets/logo_raw.png").convert("RGBA")
# 头部用小图
src.resize((128, 128), Image.LANCZOS).save("assets/logo128.png")
src.resize((256, 256), Image.LANCZOS).save("assets/logo256.png")
sizes = [(16,16),(24,24),(32,32),(48,48),(64,64),(128,128),(256,256)]
src.save("assets/app.ico", sizes=sizes)
print("ok", src.size)

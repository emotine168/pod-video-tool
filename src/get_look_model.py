"""Tao models/aesthetic_vitb32.pt (bo cham diem hinh dep/xau) tu 2 file goc, chi can chay 1 lan:
CLIP ViT-B/32 cua OpenAI (MIT) + LAION aesthetic predictor (MIT)."""
import hashlib, os, tempfile, urllib.request
import torch

SHA = "40d365715913c9da98579312b702a82c18be219cc2a73407c4526f58eba950af"
CLIP = f"https://openaipublic.azureedge.net/clip/models/{SHA}/ViT-B-32.pt"
HEAD = "https://github.com/LAION-AI/aesthetic-predictor/raw/main/sa_0_4_vit_b_32_linear.pth"
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "models", "aesthetic_vitb32.pt")

with tempfile.TemporaryDirectory() as d:
    a, b = os.path.join(d, "clip.pt"), os.path.join(d, "head.pth")
    print("Dang tai (340 MB)...")
    urllib.request.urlretrieve(CLIP, a)
    urllib.request.urlretrieve(HEAD, b)
    if hashlib.sha256(open(a, "rb").read()).hexdigest() != SHA:
        raise SystemExit("File tai ve bi loi, chay lai.")
    net = torch.jit.load(a, map_location="cpu").state_dict()
    out = {k[7:]: v.half().clone() for k, v in net.items() if k.startswith("visual.")}
    del net
    head = torch.load(b, map_location="cpu", weights_only=True)
    out["aes.w"], out["aes.b"] = head["weight"].float(), head["bias"].float()
    torch.save(out, OUT)
print("Xong:", OUT)

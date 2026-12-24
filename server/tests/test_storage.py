import io

from PIL import Image


def test_other_formats(client):
    for fmt in ["JPEG", "WEBP"]:
        buf = io.BytesIO()
        Image.new("RGB", (25, 40)).save(buf, fmt)
        result = client.post(
            "/spaces/personal/items",
            files={"file": ("a.png", buf.getvalue())},
            headers={"Idempotency-Key": fmt},
        )
        assert result.status_code == 201
        path = "/items/" + result.json()["id"]
        asset = client.get(path).json()["assets"][0]
        assert asset["mime"] == "image/" + fmt.lower()
        assert client.get("/assets/" + asset["id"]).content == buf.getvalue()
        client.delete(path)


def test_storage(client):
    url = "/spaces/personal/items"
    headers = {"Idempotency-Key": "first"}

    def post(data):
        return client.post(url, files={"file": ("a.png", data)}, headers=headers)

    assert post(b"<svg/>").status_code == 422
    buf = io.BytesIO()
    Image.new("RGB", (20, 20)).save(buf, "PNG")
    data = buf.getvalue()
    r = post(data)
    assert r.status_code == 201, r.text
    i = r.json()["id"]
    assert post(data).json()["id"] == i
    assert client.get(url).status_code == 200
    assert client.get(url, params={"q": "с кукурузой"}).status_code == 200
    assert post(b"other").status_code == 409
    path = "/items/" + i
    a = "/assets/" + client.get(path).json()["assets"][0]["id"]
    assert client.get(a).content == data
    assert client.get(a + "?size=160").headers["content-type"] == "image/webp"
    assert client.delete(path).status_code == 200
    assert client.get(a).status_code == 404
    assert client.get(path).status_code == 404

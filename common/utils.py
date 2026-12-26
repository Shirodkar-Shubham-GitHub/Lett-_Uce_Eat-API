import io
from PIL import Image
from django.core.files.uploadedfile import SimpleUploadedFile


def generate_test_image(filename="test_image.jpg", size=(100, 100), color="blue"):
    """
    Generates a valid dummy in-memory image for automated testing.
    """
    image_io = io.BytesIO()
    image = Image.new("RGB", size, color=color)
    image.save(image_io, format="JPEG")
    image_io.seek(0)
    return SimpleUploadedFile(filename, image_io.read(), content_type="image/jpeg")

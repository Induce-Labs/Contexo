from app.services.classification import classify_saved_item, detect_source_section


def test_classify_youtube_link() -> None:
    result = classify_saved_item(source_url="https://www.youtube.com/watch?v=abc")
    assert result.content_type == "link"
    assert result.category_id == "links"
    assert result.source_section == "youtube"


def test_classify_instagram_photo_post_as_image() -> None:
    result = classify_saved_item(source_url="https://www.instagram.com/p/abc123/")
    assert result.content_type == "image"
    assert result.category_id == "images"
    assert result.source_section is None


def test_classify_instagram_reel_stays_link() -> None:
    result = classify_saved_item(source_url="https://www.instagram.com/reel/abc123/")
    assert result.content_type == "link"
    assert result.category_id == "links"
    assert result.source_section == "instagram"


def test_classify_instagram_reel_overrides_image_hint() -> None:
    """Clients must not dump reels into Images via content_type_hint=image."""
    result = classify_saved_item(
        source_url="https://www.instagram.com/reel/abc123/",
        content_type_hint="image",
    )
    assert result.content_type == "link"
    assert result.category_id == "links"
    assert result.source_section == "instagram"


def test_classify_instagram_reels_path_overrides_image_hint() -> None:
    result = classify_saved_item(
        source_url="https://www.instagram.com/reels/xyz789/",
        content_type_hint="image",
    )
    assert result.content_type == "link"
    assert result.category_id == "links"
    assert result.source_section == "instagram"


def test_classify_unknown_website_goes_to_websites_not_custom_section() -> None:
    result = classify_saved_item(source_url="https://random-blog.example.org/post")
    assert result.source_section == "websites"
    assert result.source_domain == "random-blog.example.org"


def test_classify_unrecognised_non_http_to_others() -> None:
    domain, section = detect_source_section("not-a-url")
    assert section == "others"
    assert domain is None


def test_classify_pdf_and_image_by_mime() -> None:
    pdf = classify_saved_item(mime_type="application/pdf", source_url=None)
    assert pdf.category_id == "pdfs"
    image = classify_saved_item(mime_type="image/png", source_url=None)
    assert image.category_id == "images"


def test_classify_selected_text() -> None:
    result = classify_saved_item(has_selected_text=True)
    assert result.category_id == "texts"

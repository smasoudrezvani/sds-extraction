"""Join page texts and cut out numbered SDS subsections (1.1, 2.2)."""

# A page that ends without a newline must not glue onto the next page's first line.
PAGE_SEPARATOR = "\n"


def join_pages(pages: list[str]) -> str:
    """Join all page texts into one text, so a section can run across a page break.

    Args:
        pages: Text of each page, in page order.

    Returns:
        The whole document text.
    """
    return PAGE_SEPARATOR.join(pages)

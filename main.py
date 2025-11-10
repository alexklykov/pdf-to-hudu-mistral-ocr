import os
import base64
import tkinter as tk
from tkinter import filedialog
import requests
import logging
import sys
from dotenv import load_dotenv
from markdown import markdown
from typing import Any, Dict, Optional, List
from bleach import clean

# Load environment variables
load_dotenv()

# Configure logging
logging.basicConfig(level=logging.INFO, format='%(levelname)s: %(message)s')
logger = logging.getLogger(__name__)

mistral_api_key = os.getenv('MISTRAL_API_KEY')
mistral_ocr_endpoint = os.getenv('AZURE_OCR_ENDPOINT')
HUDU_API_KEY = os.getenv('HUDU_API_KEY')
HUDU_API_URL = os.getenv('HUDU_API_URL')

# Validate required environment variables
required_env_vars = {
    'MISTRAL_API_KEY': mistral_api_key,
    'AZURE_OCR_ENDPOINT': mistral_ocr_endpoint,
    'HUDU_API_KEY': HUDU_API_KEY,
    'HUDU_API_URL': HUDU_API_URL
}

missing_vars = [key for key, value in required_env_vars.items() if not value]
if missing_vars:
    logger.error(f"Missing required environment variables: {', '.join(missing_vars)}")
    sys.exit(1)

# Constants
MISTRAL_MODEL = "mistral-ocr-latest"
OCR_TIMEOUT = 120
HUDU_TIMEOUT = 30
DEFAULT_COMPANY_ID = 48
HTML_TITLE = "Title"

mistral_headers = {
    "Authorization": f"Bearer {mistral_api_key}",
    "Content-Type": "application/json"
}

hudu_headers = {
    "Content-Type": "application/json",
    "x-api-key": HUDU_API_KEY
}
        
def select_pdf_file():
        """Open file dialog to select a PDF file"""
        root = tk.Tk()
        root.withdraw()  # Hide the main window
        
        file_path = filedialog.askopenfilename(
            title="Select PDF file for OCR",
            filetypes=[
                ("PDF files", "*.pdf"),
                ("All files", "*.*")
            ]
        )
        
        root.destroy()
        return file_path

def pdf_to_base64(pdf_path: str) -> str:
    """Convert PDF file to base64 string"""
    if not pdf_path or not os.path.isfile(pdf_path):
        raise ValueError(f"Invalid PDF file path: {pdf_path}")

    try:
        with open(pdf_path, 'rb') as pdf_file:
            pdf_data = pdf_file.read()
            if not pdf_data:
                raise ValueError(f"PDF file is empty: {pdf_path}")
            base64_string = base64.b64encode(pdf_data).decode('utf-8')
            return base64_string
    except IOError as e:
        raise ValueError(f"Failed to read PDF file: {e}")

def mistral_ocr(pdf_path: str) -> Optional[Dict]:
    """Original OCR function that takes a file path"""
    try:
        # Convert PDF to base64
        base64_pdf = pdf_to_base64(pdf_path)

        payload = {
            "model": MISTRAL_MODEL,
            "document": {
                "type": "document_url",
                "document_url": f"data:application/pdf;base64,{base64_pdf}"
            },
            "include_image_base64": True
        }

        response = requests.post(
            mistral_ocr_endpoint,
            headers=mistral_headers,
            json=payload,
            timeout=OCR_TIMEOUT
        )

        if response.status_code == 200:
            return response.json()
        else:
            logger.error(f"OCR API failed with status {response.status_code}: {response.text}")
            return None
    except requests.exceptions.Timeout:
        logger.error("OCR API request timed out")
        return None
    except requests.exceptions.RequestException as e:
        logger.error(f"OCR API request failed: {e}")
        return None
    except Exception as e:
        logger.error(f"Unexpected error during OCR: {e}")
        return None


def mistral_ocr_from_base64(base64_pdf_content: str) -> Optional[Dict]:
    """OCR function that takes base64 PDF content directly"""
    if not base64_pdf_content:
        return None

    payload = {
        "model": MISTRAL_MODEL,
        "document": {
            "type": "document_url",
            "document_url": f"data:application/pdf;base64,{base64_pdf_content}"
        },
        "include_image_base64": True
    }

    try:
        response = requests.post(
            mistral_ocr_endpoint,
            headers=mistral_headers,
            json=payload,
            timeout=OCR_TIMEOUT
        )

        if response.status_code != 200:
            logger.error(f"OCR API failed with status {response.status_code}: {response.text}")
            return None

        raw_response = response.text
        if not raw_response or raw_response.strip() == '' or raw_response.strip().lower() in ['null', 'none']:
            logger.error("OCR API returned empty or null response")
            return None

        try:
            response_data = response.json()
            if response_data is None:
                logger.error("OCR API returned null JSON")
                return None

            return response_data

        except Exception as e:
            logger.error(f"Failed to parse JSON response: {e}")
            return None
    except requests.exceptions.Timeout:
        logger.error("OCR API request timed out")
        return None
    except requests.exceptions.RequestException as e:
        logger.error(f"OCR API request failed: {e}")
        return None
    except Exception as e:
        logger.error(f"Unexpected error during OCR: {e}")
        return None
    
def replace_images_in_markdown(markdown_str: str, images_dict: Dict[str, str]) -> str:
    """
    Replace image placeholders in markdown with base64-encoded images.

    Args:
        markdown_str: Markdown text containing image placeholders
        images_dict: Dictionary mapping image IDs to base64 strings

    Returns:
        Markdown text with images replaced by base64 data
    """
    for img_name, base64_str in images_dict.items():
        markdown_str = markdown_str.replace(
            f"![{img_name}]({img_name})", f"![{img_name}]({base64_str})"
        )
    return markdown_str

def get_combined_markdown(ocr_response: Optional[Dict]) -> str:
    if not ocr_response or 'pages' not in ocr_response:
        return ""
    extracted_text = []
    for page in ocr_response['pages']:
        page_num = page.get('index', 0) + 1  # Convert 0-based to 1-based
        markdown_content = page.get('markdown', '')
        
        if markdown_content:
            # Handle images in this page
            images = page.get('images', [])
            if images:
                # Create image dictionary for this page
                image_data = {}
                for img in images:
                    img_id = img.get('id', '')
                    img_base64 = img.get('image_base64', '')
                    if img_id and img_base64:
                        image_data[img_id] = img_base64
                
                # Replace image placeholders with actual base64 data
                markdown_content = replace_images_in_markdown(markdown_content, image_data)
            
            extracted_text.append(f"## Page {page_num}\n\n{markdown_content}\n")
    
    
    return "\n".join(extracted_text)

def create_html_from_markdown(combined_markdown: str) -> str:
    html_body = markdown(
        combined_markdown,
        extensions=[
            "tables",       # enables Markdown tables
            "fenced_code",  # triple-backtick code blocks (future-proofing)
            "toc",          # optional: allows a Table of Contents if you want it
            "nl2br",        # treat bare newlines as <br> inside paragraphs
        ],
    )

    # Sanitize HTML to prevent XSS
    html_body = clean(
        html_body,
        tags=[
            'p', 'br', 'strong', 'em', 'u', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6',
            'ul', 'ol', 'li', 'blockquote', 'code', 'pre', 'table', 'thead', 'tbody',
            'tr', 'th', 'td', 'img', 'a'
        ],
        attributes={
            'img': ['src', 'alt'],
            'a': ['href'],
            'th': ['colspan', 'rowspan'],
            'td': ['colspan', 'rowspan']
        },
        strip=True
    )

    html_doc = f"""<!doctype html>
    <html lang="en">
    <head>
    <meta charset="utf-8" />
    <meta name="viewport" content="width=device-width,initial-scale=1" />
    <title>{HTML_TITLE}</title>
    <style>
        body {{ font-family: system-ui, -apple-system, Segoe UI, Roboto, Arial, sans-serif; line-height: 1.5; padding: 2rem; max-width: 100%; margin: auto; }}
        h1, h2, h3 {{ line-height: 1.2; }}
        table {{ border-collapse: collapse; width: 100%; margin: 1rem 0; }}
        th, td {{ border: 1px solid #ddd; padding: 8px; vertical-align: top; }}
        th {{ background: #f5f5f5; text-align: left; }}
        code, pre {{ font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; }}
    </style>
    <!-- MathJax renders LaTeX like $\boxtimes$ and $2^{{nd}}$ -->
    <script>
        window.MathJax = {{
        tex: {{ inlineMath: [['$','$'], ['\\\\(','\\\\)']] }},
        options: {{ skipHtmlTags: ['script','noscript','style','textarea','pre','code'] }}
        }};
    </script>
    <script defer src="https://cdn.jsdelivr.net/npm/mathjax@3/es5/tex-mml-chtml.js"></script>
    </head>
    <body>
    {html_body}
    </body>
    </html>
    """

    return html_doc

def send_to_hudu(html_content: str, article_name: str, company_id: int = DEFAULT_COMPANY_ID) -> Optional[Dict]:
    """Send HTML content to Hudu API"""

    url = f"{HUDU_API_URL.rstrip('/')}/api/v1/articles"

    payload = {
        "name": article_name,
        "content": html_content,
        "company_id": company_id
    }

    try:
        response = requests.post(url, headers=hudu_headers, json=payload, timeout=HUDU_TIMEOUT)

        if response.status_code in [200, 201]:
            return response.json()
        else:
            logger.error(f"Hudu API failed with status {response.status_code}: {response.text}")
            return None

    except requests.exceptions.Timeout:
        logger.error("Hudu API request timed out")
        return None
    except requests.exceptions.RequestException as e:
        logger.error(f"Hudu API request failed: {e}")
        return None
    except Exception as e:
        logger.error(f"Unexpected error sending to Hudu: {e}")
        return None
    
def main() -> int:
    """Main function to process a PDF through OCR and upload to Hudu"""
    try:
        # Select PDF file
        pdf_path = select_pdf_file()
        if not pdf_path:
            logger.error("No PDF file selected")
            return 1

        logger.info(f"Processing PDF: {pdf_path}")

        # Perform OCR
        ocr_response = mistral_ocr(pdf_path)
        if not ocr_response:
            logger.error("OCR processing failed")
            return 1

        # Convert to HTML
        combined_markdown = get_combined_markdown(ocr_response)
        if not combined_markdown:
            logger.error("No content extracted from OCR")
            return 1

        html_content = create_html_from_markdown(combined_markdown)

        # Upload to Hudu
        article_name = f"OCR: {os.path.splitext(os.path.basename(pdf_path))[0]}"
        result = send_to_hudu(html_content, article_name)
        if not result:
            logger.error("Failed to upload to Hudu")
            return 1

        logger.info("Successfully processed and uploaded PDF")
        return 0

    except KeyboardInterrupt:
        logger.info("Operation cancelled by user")
        return 1
    except Exception as e:
        logger.error(f"Unexpected error: {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())   

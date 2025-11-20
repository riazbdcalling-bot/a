from flask import Flask, request, render_template, jsonify, session, send_from_directory
import os
import base64
from openai import OpenAI
from werkzeug.utils import secure_filename
from dotenv import load_dotenv
import json
import uuid
import shutil

# Load environment variables from .env file
load_dotenv()

app = Flask(__name__)
app.secret_key = os.getenv('SECRET_KEY', 'your-secret-key-here-change-in-production')

# Configuration
app.config['MAX_CONTENT_LENGTH'] = 16 * 1024 * 1024  # 16MB max file size
app.config['TEMP_FOLDER'] = 'temp_uploads'
ALLOWED_EXTENSIONS = {'png', 'jpg', 'jpeg', 'gif', 'webp'}

# Create temp folder if it doesn't exist
os.makedirs(app.config['TEMP_FOLDER'], exist_ok=True)

# Initialize OpenAI client
client = OpenAI(api_key=os.getenv('OPENAI_API_KEY'))

def allowed_file(filename):
    """Check if file extension is allowed"""
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS

def encode_image(image_path):
    """Encode image to base64"""
    with open(image_path, "rb") as image_file:
        return base64.b64encode(image_file.read()).decode('utf-8')

def get_session_folder():
    """Get or create session-specific folder"""
    if 'session_id' not in session:
        session['session_id'] = str(uuid.uuid4())
    
    session_folder = os.path.join(app.config['TEMP_FOLDER'], session['session_id'])
    os.makedirs(session_folder, exist_ok=True)
    return session_folder

def cleanup_session_folder():
    """Clean up session folder"""
    if 'session_id' in session:
        session_folder = os.path.join(app.config['TEMP_FOLDER'], session['session_id'])
        if os.path.exists(session_folder):
            shutil.rmtree(session_folder)

def describe_hairstyle(image_path):
    """Generate description for a single hairstyle image"""
    try:
        base64_image = encode_image(image_path)
        
        response = client.chat.completions.create(
            model="gpt-4o",
            messages=[
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "text",
                            "text": """Describe ONLY the haircut/hairstyle in this image. Focus on:
                            - Hair length (short/medium/long)
                            - Cut type (layered, bob, fade, undercut, etc.)
                            - Texture (straight/wavy/curly/coily)
                            - Shape and structure
                            - Styling (how it's arranged)
                            
                            IGNORE: Hair color, face features, skin tone, accessories.
                            Keep it under 40 words, focus only on the haircut structure."""
                        },
                        {
                            "type": "image_url",
                            "image_url": {
                                "url": f"data:image/jpeg;base64,{base64_image}",
                                "detail": "low"
                            }
                        }
                    ]
                }
            ],
            max_tokens=100,
            temperature=0.3
        )
        
        return response.choices[0].message.content.strip()
    
    except Exception as e:
        print(f"Error describing image: {str(e)}")
        return "Unable to generate description"

def compare_hairstyles(input_image_path, reference_image_path):
    """Compare two hairstyle images and return similarity percentage with reasoning"""
    try:
        # Encode both images
        input_base64 = encode_image(input_image_path)
        reference_base64 = encode_image(reference_image_path)
        
        # Ask GPT-4 Vision to compare the hairstyles
        response = client.chat.completions.create(
            model="gpt-4o",
            messages=[
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "text",
                            "text": """Compare ONLY the haircut/hairstyle structure in these two images. 
                            
                            Focus ONLY on:
                            - Hair length match
                            - Cut/style type similarity (layers, bob, fade, etc.)
                            - Texture similarity (straight/wavy/curly)
                            - Overall shape and structure
                            - Styling approach
                            
                            COMPLETELY IGNORE:
                            - Hair color or highlights
                            - Face features (eyes, nose, skin, etc.)
                            - Accessories
                            - Background
                            
                            Respond with ONLY this JSON format (no extra text):
                            {"similarity": 85, "reason": "Both have medium-length layered cuts with similar texture"}
                            
                            Where similarity is 0-100 based purely on haircut structure match."""
                        },
                        {
                            "type": "image_url",
                            "image_url": {
                                "url": f"data:image/jpeg;base64,{input_base64}",
                                "detail": "low"
                            }
                        },
                        {
                            "type": "image_url",
                            "image_url": {
                                "url": f"data:image/jpeg;base64,{reference_base64}",
                                "detail": "low"
                            }
                        }
                    ]
                }
            ],
            max_tokens=150,
            temperature=0.3
        )
        
        # Parse the response
        result_text = response.choices[0].message.content.strip()
        
        # Try to extract JSON if there's extra text
        if '```' in result_text:
            result_text = result_text.split('```json')[1].split('```')[0].strip()
        elif '```' in result_text:
            result_text = result_text.split('```')[1].split('```')[0].strip()
        
        # Remove any markdown or extra formatting
        result_text = result_text.replace('```json', '').replace('```', '').strip()
        
        print(f"API Response: {result_text}")  # Debug log
        
        result = json.loads(result_text)
        return result['similarity'], result.get('reason', 'Comparison completed')
    
    except json.JSONDecodeError as e:
        print(f"JSON parsing error: {str(e)}")
        print(f"Response was: {result_text}")
        return 0, "Unable to parse comparison result"
    except Exception as e:
        print(f"Error comparing images: {str(e)}")
        return 0, f"Error: {str(e)}"


@app.route('/upload_reference', methods=['POST'])
def upload_reference():
    """Handle reference image uploads"""
    if 'images' not in request.files:
        return jsonify({'error': 'No images provided'}), 400
    
    files = request.files.getlist('images')
    
    if len(files) == 0:
        return jsonify({'error': 'No files selected'}), 400
    
    session_folder = get_session_folder()
    reference_folder = os.path.join(session_folder, 'reference')
    os.makedirs(reference_folder, exist_ok=True)
    
    uploaded_files = []
    
    for file in files:
        if file.filename == '':
            continue
            
        if not allowed_file(file.filename):
            continue
        
        try:
            # Generate unique filename
            unique_filename = f"{uuid.uuid4()}_{secure_filename(file.filename)}"
            filepath = os.path.join(reference_folder, unique_filename)
            file.save(filepath)
            uploaded_files.append(unique_filename)
        except Exception as e:
            print(f"Error uploading file: {str(e)}")
    
    if len(uploaded_files) == 0:
        return jsonify({'error': 'No valid images uploaded'}), 400
    
    return jsonify({
        'success': True,
        'count': len(uploaded_files),
        'files': uploaded_files
    })

@app.route('/analyze', methods=['POST'])
def analyze():
    """Handle input image upload and comparison"""
    # Check if file is in request
    if 'image' not in request.files:
        return jsonify({'error': 'No image file provided'}), 400
    
    file = request.files['image']
    
    # Check if file is selected
    if file.filename == '':
        return jsonify({'error': 'No file selected'}), 400
    
    # Check if file type is allowed
    if not allowed_file(file.filename):
        return jsonify({'error': 'Invalid file type. Allowed: PNG, JPG, JPEG, GIF, WEBP'}), 400
    
    try:
        session_folder = get_session_folder()
        reference_folder = os.path.join(session_folder, 'reference')
        
        # Check if reference images exist
        if not os.path.exists(reference_folder) or len(os.listdir(reference_folder)) == 0:
            return jsonify({
                'error': 'Please upload reference images first'
            }), 400
        
        # Save the uploaded input file temporarily
        input_filename = f"{uuid.uuid4()}_{secure_filename(file.filename)}"
        input_filepath = os.path.join(session_folder, input_filename)
        file.save(input_filepath)
        
        # Get description of input image
        input_description = describe_hairstyle(input_filepath)
        
        # Get all reference images
        reference_images = [f for f in os.listdir(reference_folder) if allowed_file(f)]
        
        # Compare with each reference image
        results = []
        for ref_image in reference_images:
            ref_path = os.path.join(reference_folder, ref_image)
            
            # Get description of reference image
            ref_description = describe_hairstyle(ref_path)
            
            # Compare the two images
            similarity, reason = compare_hairstyles(input_filepath, ref_path)
            
            results.append({
                'image': ref_image,
                'similarity': round(similarity, 1),
                'description': ref_description,
                'reason': reason
            })
        
        # Sort by similarity (highest first)
        results.sort(key=lambda x: x['similarity'], reverse=True)
        
        # Clean up input file (keep reference files for potential re-analysis)
        os.remove(input_filepath)
        
        return jsonify({
            'success': True,
            'input_description': input_description,
            'matches': results
        })
    
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/reference_image/<filename>')
def serve_reference_image(filename):
    """Serve reference images from session folder"""
    if 'session_id' not in session:
        return jsonify({'error': 'No session found'}), 404
    
    session_folder = os.path.join(app.config['TEMP_FOLDER'], session['session_id'])
    reference_folder = os.path.join(session_folder, 'reference')
    
    return send_from_directory(reference_folder, filename)

@app.route('/clear_session', methods=['POST'])
def clear_session():
    """Clear all session data and uploaded files"""
    cleanup_session_folder()
    session.clear()
    return jsonify({'success': True})

if __name__ == '__main__':
    # Check if API key is set
    if not os.getenv('OPENAI_API_KEY'):
        print("WARNING: OPENAI_API_KEY environment variable is not set!")
        print("Set it in .env file: OPENAI_API_KEY='your-api-key-here'")
    
    print("\nAI Hairstyle Matcher - Dynamic Reference Upload Mode")
    print("Users will upload reference images each session\n")
    
    app.run(debug=True, host='0.0.0.0', port=8080)
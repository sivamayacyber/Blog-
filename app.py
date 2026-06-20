import os
from datetime import datetime
from flask import Flask, render_template, request, redirect, url_for, flash, jsonify
from flask_sqlalchemy import SQLAlchemy
from flask_login import LoginManager, UserMixin, login_user, logout_user, login_required, current_user
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename

app = Flask(__name__)
app.config['SECRET_KEY'] = 'change-this-secret-key'
app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///blog.db'
app.config['UPLOAD_FOLDER'] = os.path.join('static', 'uploads')
app.config['MAX_CONTENT_LENGTH'] = 16 * 1024 * 1024  # 16MB max upload

db = SQLAlchemy(app)
login_manager = LoginManager(app)
login_manager.login_view = 'login'

ALLOWED_EXTENSIONS = {'png', 'jpg', 'jpeg', 'gif', 'webp'}


def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS


def save_image(file):
    """Saves an uploaded image with a unique filename, returns stored filename or None."""
    if file and file.filename and allowed_file(file.filename):
        filename = secure_filename(file.filename)
        unique_name = f"{datetime.utcnow().strftime('%Y%m%d%H%M%S%f')}_{filename}"
        file.save(os.path.join(app.config['UPLOAD_FOLDER'], unique_name))
        return unique_name
    return None


# ---------- Models ----------

class User(db.Model, UserMixin):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    email = db.Column(db.String(120), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    posts = db.relationship('Post', backref='author', lazy=True, cascade='all, delete-orphan')
    comments = db.relationship('Comment', backref='author', lazy=True, cascade='all, delete-orphan')

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)


class Post(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(200), nullable=False)
    content = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)

    images = db.relationship('PostImage', backref='post', lazy=True, cascade='all, delete-orphan')
    comments = db.relationship('Comment', backref='post', lazy=True, cascade='all, delete-orphan',
                                order_by='Comment.created_at')


class PostImage(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    filename = db.Column(db.String(255), nullable=False)
    post_id = db.Column(db.Integer, db.ForeignKey('post.id'), nullable=False)


class Comment(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    content = db.Column(db.Text, nullable=False)
    image = db.Column(db.String(255), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    post_id = db.Column(db.Integer, db.ForeignKey('post.id'), nullable=False)


@login_manager.user_loader
def load_user(user_id):
    return User.query.get(int(user_id))


# ---------- Auth Routes ----------

@app.route('/register', methods=['GET', 'POST'])
def register():
    if current_user.is_authenticated:
        return redirect(url_for('blog'))
    if request.method == 'POST':
        username = request.form['username'].strip()
        email = request.form['email'].strip()
        password = request.form['password']

        if User.query.filter_by(username=username).first():
            flash('Username already taken.', 'danger')
            return redirect(url_for('register'))
        if User.query.filter_by(email=email).first():
            flash('Email already registered.', 'danger')
            return redirect(url_for('register'))

        user = User(username=username, email=email)
        user.set_password(password)
        db.session.add(user)
        db.session.commit()
        flash('Registration successful. Please log in.', 'success')
        return redirect(url_for('login'))

    return render_template('register.html')


@app.route('/login', methods=['GET', 'POST'])
def login():
    if current_user.is_authenticated:
        return redirect(url_for('blog'))
    if request.method == 'POST':
        username = request.form['username'].strip()
        password = request.form['password']
        user = User.query.filter_by(username=username).first()

        if user and user.check_password(password):
            login_user(user)
            return redirect(url_for('blog'))
        flash('Invalid username or password.', 'danger')

    return render_template('login.html')


@app.route('/logout')
@login_required
def logout():
    logout_user()
    return redirect(url_for('login'))


# ---------- Blog Routes ----------

@app.route('/')
def index():
    return redirect(url_for('blog')) if current_user.is_authenticated else redirect(url_for('login'))


@app.route('/blog')
@login_required
def blog():
    query = Post.query

    author = request.args.get('author', '').strip()
    date = request.args.get('date', '').strip()

    if author:
        query = query.join(User).filter(User.username.ilike(f'%{author}%'))
    if date:
        try:
            day = datetime.strptime(date, '%Y-%m-%d').date()
            query = query.filter(db.func.date(Post.created_at) == day)
        except ValueError:
            pass

    posts = query.order_by(Post.created_at.desc()).all()
    authors = [u.username for u in User.query.order_by(User.username).all()]

    return render_template('blog.html', posts=posts, authors=authors,
                            filter_author=author, filter_date=date)


@app.route('/post/new', methods=['GET', 'POST'])
@login_required
def new_post():
    if request.method == 'POST':
        title = request.form['title'].strip()
        content = request.form['content'].strip()

        if not title or not content:
            flash('Title and content are required.', 'danger')
            return redirect(url_for('new_post'))

        post = Post(title=title, content=content, user_id=current_user.id)
        db.session.add(post)
        db.session.flush()  # get post.id before commit

        for file in request.files.getlist('images'):
            filename = save_image(file)
            if filename:
                db.session.add(PostImage(filename=filename, post_id=post.id))

        db.session.commit()
        flash('Post published.', 'success')
        return redirect(url_for('blog'))

    return render_template('post_form.html', post=None)


@app.route('/post/<int:post_id>')
@login_required
def view_post(post_id):
    post = Post.query.get_or_404(post_id)
    return render_template('post_detail.html', post=post)


@app.route('/post/<int:post_id>/edit', methods=['GET', 'POST'])
@login_required
def edit_post(post_id):
    post = Post.query.get_or_404(post_id)
    if post.user_id != current_user.id:
        flash('You can only edit your own posts.', 'danger')
        return redirect(url_for('blog'))

    if request.method == 'POST':
        post.title = request.form['title'].strip()
        post.content = request.form['content'].strip()
        post.updated_at = datetime.utcnow()

        remove_ids = request.form.getlist('remove_images')
        for img_id in remove_ids:
            img = PostImage.query.get(int(img_id))
            if img and img.post_id == post.id:
                img_path = os.path.join(app.config['UPLOAD_FOLDER'], img.filename)
                if os.path.exists(img_path):
                    os.remove(img_path)
                db.session.delete(img)

        for file in request.files.getlist('images'):
            filename = save_image(file)
            if filename:
                db.session.add(PostImage(filename=filename, post_id=post.id))

        db.session.commit()
        flash('Post updated.', 'success')
        return redirect(url_for('view_post', post_id=post.id))

    return render_template('post_form.html', post=post)


@app.route('/post/<int:post_id>/delete', methods=['POST'])
@login_required
def delete_post(post_id):
    post = Post.query.get_or_404(post_id)
    if post.user_id != current_user.id:
        flash('You can only delete your own posts.', 'danger')
        return redirect(url_for('blog'))

    for img in post.images:
        img_path = os.path.join(app.config['UPLOAD_FOLDER'], img.filename)
        if os.path.exists(img_path):
            os.remove(img_path)

    db.session.delete(post)
    db.session.commit()
    flash('Post deleted.', 'success')
    return redirect(url_for('blog'))


# ---------- Comment Routes (AJAX) ----------

@app.route('/post/<int:post_id>/comment', methods=['POST'])
@login_required
def add_comment(post_id):
    post = Post.query.get_or_404(post_id)
    content = request.form.get('content', '').strip()

    if not content:
        return jsonify({'error': 'Comment cannot be empty.'}), 400

    filename = save_image(request.files.get('image'))
    comment = Comment(content=content, image=filename, user_id=current_user.id, post_id=post.id)
    db.session.add(comment)
    db.session.commit()

    return jsonify({
        'id': comment.id,
        'content': comment.content,
        'image': url_for('static', filename=f'uploads/{filename}') if filename else None,
        'author': current_user.username,
        'created_at': comment.created_at.strftime('%d %b %Y, %I:%M %p'),
        'updated_at': None,
        'can_edit': True
    })


@app.route('/comment/<int:comment_id>/edit', methods=['POST'])
@login_required
def edit_comment(comment_id):
    comment = Comment.query.get_or_404(comment_id)
    if comment.user_id != current_user.id:
        return jsonify({'error': 'You can only edit your own comments.'}), 403

    content = request.form.get('content', '').strip()
    if not content:
        return jsonify({'error': 'Comment cannot be empty.'}), 400

    comment.content = content
    comment.updated_at = datetime.utcnow()

    file = request.files.get('image')
    if file and file.filename:
        filename = save_image(file)
        if filename:
            comment.image = filename

    db.session.commit()

    return jsonify({
        'id': comment.id,
        'content': comment.content,
        'image': url_for('static', filename=f'uploads/{comment.image}') if comment.image else None,
        'updated_at': comment.updated_at.strftime('%d %b %Y, %I:%M %p')
    })


@app.route('/comment/<int:comment_id>/delete', methods=['POST'])
@login_required
def delete_comment(comment_id):
    comment = Comment.query.get_or_404(comment_id)
    if comment.user_id != current_user.id:
        return jsonify({'error': 'You can only delete your own comments.'}), 403

    db.session.delete(comment)
    db.session.commit()
    return jsonify({'success': True})


if __name__ == '__main__':
    with app.app_context():
        db.create_all()
    app.run(debug=True)

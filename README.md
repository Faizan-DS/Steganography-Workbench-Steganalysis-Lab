# Steganography-Workbench-Steganalysis-Lab
A localhost-only, fully offline teaching tool for exploring steganography and steganalysis. Hide text or files inside PNG/JPEG images and 16-bit WAV audio, then see how well the hidden data survives and how a detector could find it.
Features

Three LSB hiding schemes: Sequential, Key-Randomized PRNG and Redundant (majority vote).
A CRC32-checked packet header, so a wrong key or tampered file fails safely instead of returning garbage.
Quality metrics: MSE, PSNR, SNR and SHA-256.
Robustness stress-test: JPEG compression, resize, Gaussian noise, salt-and-pepper and crop, measured by bit error rate (BER).
Steganalysis lab: LSB entropy, chi-square and noise-residual checks combined into a 0–100 detection score, with bit-plane views and a heatmap.
Brute-force key recovery over a wordlist.
Security controls: hashed passwords, CSRF tokens, session timeout and upload validation.
Over 100 automated tests.

Tech stack: Python 3.10+, Flask, Pillow, NumPy, SQLite

Course project: Information Security, 3rd Semester (A-2), Dawood University of Engineering & Technology
Instructor: Engr. Abdul Razaque

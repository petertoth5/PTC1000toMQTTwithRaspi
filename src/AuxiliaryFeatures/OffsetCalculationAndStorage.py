import os

def read_and_convert(file_path):
    try:
        with open(file_path) as file:
            text = file.read()
            value = float(text.strip())
            return value
    except (OSError, ValueError) as e:
        print(f"Warning: cannot read {file_path} ({e}), using offset 0.")
        return 0.0

def write_value(tempOffset, file_path):
    # Write a new file and swap it in, so a power cut cannot leave an empty one.
    temp_path = file_path + ".tmp"
    try:
        with open(temp_path, 'w') as file:
            file.write(str(tempOffset))
            file.flush()
            os.fsync(file.fileno())
        os.replace(temp_path, file_path)
        print(f"tempOffset {tempOffset} written to {file_path}")
    except Exception as e:
        print(f"Error writing value: {e}")

def compute_corrected_offset(reference_temp, current_avg_temp, old_offset):
    return old_offset + (reference_temp - current_avg_temp)

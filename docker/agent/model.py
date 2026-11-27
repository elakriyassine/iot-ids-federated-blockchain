"""MSCNN_BiLSTM_Attention : copie conforme de notebooks/04_modele_dl.ipynb (cellule 12), dimensions en arguments."""
import torch
import torch.nn as nn

N_PARAMETRES = 229603


class MSCNN_BiLSTM_Attention(nn.Module):
    def __init__(self, input_dim=39, n_classes=34):
        super().__init__()
        self.c3 = nn.Conv1d(input_dim, 64, 3, padding=1)
        self.g3 = nn.GroupNorm(8, 64)
        self.c5 = nn.Conv1d(input_dim, 64, 5, padding=2)
        self.g5 = nn.GroupNorm(8, 64)
        self.drop1 = nn.Dropout(0.3)
        self.bilstm = nn.LSTM(128, 64, num_layers=2,
                              batch_first=True, bidirectional=True,
                              dropout=0.3)
        self.attn = nn.Linear(128, 1)
        self.fc1 = nn.Linear(128, 64)
        self.drop2 = nn.Dropout(0.2)
        self.fc2 = nn.Linear(64, n_classes)

    def extract(self, x):
        x = x.permute(0, 2, 1)
        features = torch.cat((torch.relu(self.g3(self.c3(x))),
                              torch.relu(self.g5(self.c5(x)))), dim=1)
        output, _ = self.bilstm(self.drop1(features).permute(0, 2, 1))
        weights = torch.softmax(self.attn(output), dim=1)
        context = (weights * output).sum(dim=1)
        return torch.relu(self.fc1(context))

    def forward(self, x):
        return self.fc2(self.drop2(self.extract(x)))
